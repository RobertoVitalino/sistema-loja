import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import fiscal
from .forms import (AbrirCaixaForm, AjusteEstoqueForm, ClienteForm, EntradaEstoqueForm, FecharCaixaForm,
                    OrdemServicoForm, ProdutoForm)
from .forms import ItemEstoqueForm
from .models import (Atendimento, Caixa, Cliente, ItemVenda, Lancamento, MovimentoEstoque, Orcamento, OrdemServico,
                     Produto, Venda, mover_estoque)

gerente = user_passes_test(lambda u: u.is_staff)


def _ini(d):
    """Valores iniciais só para cadastro novo, sem os vazios."""
    return {k: v for k, v in d.items() if v not in (None, "")}


def _dia(d):
    tz = timezone.get_current_timezone()
    return timezone.make_aware(datetime.combine(d, time.min), tz)


@login_required
def painel(request):
    hoje = timezone.localdate()
    vendas_hoje = Venda.objects.filter(status=Venda.FINALIZADA, data__gte=_dia(hoje))
    total = vendas_hoje.aggregate(t=Sum("total"))["t"] or Decimal(0)
    qtd = vendas_hoje.count()
    em_andamento = OrdemServico.objects.exclude(status__in=[OrdemServico.ENTREGUE, OrdemServico.RECUSADA])
    return render(request, "loja/painel.html", {
        "total_hoje": total, "qtd_hoje": qtd, "ticket": total / qtd if qtd else Decimal(0),
        "os_andamento": em_andamento.count(),
        "os_prontas": em_andamento.filter(status=OrdemServico.PRONTA).count(),
        "os_atrasadas": em_andamento.filter(previsao__lt=hoje).select_related("cliente")[:8],
        "baixo": Produto.objects.filter(ativo=True, servico=False, estoque__lte=F("estoque_minimo")),
        "ultimas": Venda.objects.select_related("cliente", "vendedor")[:8],
        "caixa": Caixa.aberto_de(request.user),
        "agenda_hoje": Atendimento.objects.filter(agendado_para__gte=_dia(hoje), agendado_para__lt=_dia(hoje + timedelta(days=1)))
        .exclude(status=Atendimento.CANCELADO).select_related("cliente").prefetch_related("tecnicos").order_by("agendado_para"),
        "contas": Lancamento.objects.filter(pago_em__isnull=True, vencimento__lte=hoje + timedelta(days=3))
        .select_related("cliente", "fornecedor")[:10] if request.user.is_staff else [],
        "orc_abertos": Orcamento.objects.filter(status=Orcamento.ABERTO).count(),
    })


# ---------- Caixa / PDV ----------

@login_required
def pdv(request):
    caixa = Caixa.aberto_de(request.user)
    if not caixa:
        return redirect("abrir_caixa")
    produtos = [{"id": p.pk, "cod": p.codigo, "nome": p.nome, "cat": p.categoria, "preco": str(p.preco),
                 "est": None if p.servico else p.estoque, "serie": p.controla_serie}
                for p in Produto.objects.filter(ativo=True)]
    inicial = {"itens": [], "cliente": "", "desconto": "0", "orcamento": ""}
    orc = Orcamento.objects.filter(pk=request.GET.get("orcamento") or None).first()
    if orc:
        inicial = {"itens": [{"id": i.produto_id, "q": int(i.quantidade), "preco": str(i.preco_unitario)}
                             for i in orc.itens.all() if i.produto_id],
                   "cliente": orc.cliente_id, "desconto": str(orc.desconto), "orcamento": orc.pk}
        if any(not i.produto_id for i in orc.itens.all()):
            messages.warning(request, "Itens avulsos do orçamento (sem produto cadastrado) não entram no caixa.")
    clientes = [{"id": c.pk, "nome": c.nome, "doc": c.cpf_cnpj} for c in Cliente.objects.all()]
    return render(request, "loja/pdv.html", {"produtos": produtos, "clientes": clientes, "formas": Venda.FORMAS,
                                             "caixa": caixa, "totais": caixa.totais(), "inicial": inicial})


@login_required
def abrir_caixa(request):
    if Caixa.aberto_de(request.user):
        return redirect("pdv")
    form = AbrirCaixaForm(request.POST or None)
    if form.is_valid():
        Caixa.objects.create(operador=request.user, valor_inicial=form.cleaned_data["valor_inicial"])
        return redirect("pdv")
    return render(request, "loja/form.html", {"form": form, "titulo": "Abrir caixa", "botao": "Abrir caixa"})


@login_required
def fechar_caixa(request):
    caixa = Caixa.aberto_de(request.user)
    if not caixa:
        return redirect("painel")
    form = FecharCaixaForm(request.POST or None)
    totais = caixa.totais()
    if form.is_valid():
        caixa.valor_contado = form.cleaned_data["valor_contado"]
        caixa.fechado_em = timezone.now()
        caixa.save()
        dif = caixa.valor_contado - totais["dinheiro_esperado"]
        messages.info(request, f"Caixa fechado. Diferença no dinheiro: R$ {dif:.2f}".replace(".", ","))
        return redirect("painel")
    return render(request, "loja/fechar_caixa.html", {"form": form, "caixa": caixa, "totais": totais,
                                                      "formas": dict(Venda.FORMAS)})


def _dec(v):
    try:
        return Decimal(str(v or 0).replace(",", "."))
    except InvalidOperation:
        raise ValueError("Valor inválido.")


@login_required
@require_POST
def finalizar_venda(request):
    caixa = Caixa.aberto_de(request.user)
    if not caixa:
        return JsonResponse({"erro": "Abra o caixa antes de vender."}, status=400)
    try:
        d = json.loads(request.body)
        produtos = Produto.objects.in_bulk([int(i["id"]) for i in d.get("itens", [])])
        orc = Orcamento.objects.filter(pk=d.get("orcamento") or None).first()
        precos_orc = {i.produto_id: i.preco_unitario for i in orc.itens.all()} if orc else {}
        itens = []
        for i in d.get("itens", []):
            p = produtos[int(i["id"])]
            serie = str(i.get("serie", "")).strip()
            if p.controla_serie and not serie:
                raise ValueError(f"Informe o nº de série de {p.nome}.")
            itens.append((p, int(i["q"]), precos_orc.get(p.pk, p.preco), serie))
        forma = d.get("forma")
        if forma not in dict(Venda.FORMAS):
            raise ValueError("Escolha a forma de pagamento.")
        cliente = Cliente.objects.filter(pk=d.get("cliente") or None).first()
        recebido = _dec(d["recebido"]) if d.get("recebido") not in (None, "") else None
        with transaction.atomic():
            venda = Venda.registrar(vendedor=request.user, itens=itens, forma_pagamento=forma,
                                desconto=_dec(d.get("desconto")), cliente=cliente, caixa=caixa,
                                cpf_na_nota=d.get("cpf", ""), valor_recebido=recebido,
                                parcelas=int(d.get("parcelas") or 1))
            if recebido is not None and recebido < venda.total:
                raise ValueError("Valor recebido menor que o total.")  # desfaz a venda inteira
        if orc:
            orc.status = Orcamento.CONVERTIDO
            orc.save(update_fields=["status"])
    except (KeyError, ValueError, TypeError, json.JSONDecodeError) as e:
        return JsonResponse({"erro": str(e) or "Dados inválidos."}, status=400)
    if d.get("emitir_nota", True):
        fiscal.emitir_nfce(venda)
    return JsonResponse({"ok": True, "url": f"/vendas/{venda.pk}/"})


@login_required
def vendas(request):
    qs = Venda.objects.select_related("cliente", "vendedor")
    de, ate = request.GET.get("de"), request.GET.get("ate")
    if de:
        qs = qs.filter(data__gte=_dia(date.fromisoformat(de)))
    if ate:
        qs = qs.filter(data__lt=_dia(date.fromisoformat(ate) + timedelta(days=1)))
    return render(request, "loja/vendas.html", {"vendas": qs[:300], "de": de or "", "ate": ate or ""})


@login_required
def venda_detalhe(request, pk):
    venda = get_object_or_404(Venda.objects.select_related("cliente", "vendedor"), pk=pk)
    return render(request, "loja/venda.html", {"v": venda, "itens": venda.itens.all(),
                                               "fiscal_ativo": fiscal.configurado()})


@login_required
@require_POST
def venda_emitir_nota(request, pk):
    venda = get_object_or_404(Venda, pk=pk, status=Venda.FINALIZADA)
    if venda.nf_status in ("autorizada", "processando"):
        messages.info(request, "Esta venda já tem nota.")
    else:
        fiscal.emitir_nfce(venda)
    return redirect("venda", pk=pk)


@gerente
@require_POST
def venda_cancelar(request, pk):
    venda = get_object_or_404(Venda, pk=pk)
    try:
        if venda.nf_status == "autorizada":
            fiscal.cancelar_nfce(venda, request.POST.get("justificativa", ""))
            if venda.nf_status != "cancelada":
                messages.error(request, f"A Sefaz não cancelou a nota: {venda.nf_mensagem}")
                return redirect("venda", pk=pk)
        venda.cancelar(request.user)
        messages.success(request, "Venda cancelada e estoque devolvido.")
    except fiscal.ErroFiscal as e:
        messages.error(request, str(e))
    return redirect("venda", pk=pk)


# ---------- Produtos e estoque ----------

@login_required
def produtos(request):
    q = request.GET.get("q", "")
    qs = Produto.objects.all()
    if q:
        qs = qs.filter(Q(nome__icontains=q) | Q(codigo__icontains=q) | Q(categoria__icontains=q))
    if request.GET.get("baixo"):
        qs = qs.filter(servico=False, estoque__lte=F("estoque_minimo"))
    return render(request, "loja/produtos.html", {"produtos": qs, "q": q})


@login_required
def produto_form(request, pk=None):
    obj = get_object_or_404(Produto, pk=pk) if pk else None
    form = ProdutoForm(request.POST or None, instance=obj)
    if form.is_valid():
        novo = obj is None
        p = form.save(commit=False)
        if not novo and "estoque" in form.changed_data:
            # Mudança manual de estoque vira ajuste registrado no histórico
            diff = p.estoque - Produto.objects.get(pk=p.pk).estoque
            p.estoque -= diff
            p.save()
            mover_estoque(p, diff, MovimentoEstoque.AJUSTE, request.user, "Edição do cadastro")
        else:
            p.save()
            if novo and p.estoque and not p.servico:
                MovimentoEstoque.objects.create(produto=p, tipo=MovimentoEstoque.ENTRADA, quantidade=p.estoque,
                                                custo_unitario=p.custo, usuario=request.user,
                                                observacao="Estoque inicial")
        messages.success(request, f"{p.nome} salvo.")
        return redirect("produtos")
    return render(request, "loja/form.html", {"form": form, "titulo": obj.nome if obj else "Novo produto",
                                              "voltar": "produtos"})


@login_required
def entrada_estoque(request):
    form = EntradaEstoqueForm(request.POST or None, initial=_ini({"produto": request.GET.get("produto")}))
    if form.is_valid():
        p, cd = form.cleaned_data["produto"], form.cleaned_data
        if cd["custo"] is not None:
            p.custo = cd["custo"]
            p.save(update_fields=["custo"])
        mover_estoque(p, cd["quantidade"], MovimentoEstoque.ENTRADA, request.user, cd["observacao"], p.custo)
        messages.success(request, f"Entrada de {cd['quantidade']} {p.nome}. Estoque agora: {p.estoque}.")
        return redirect("entrada_estoque")
    return render(request, "loja/form.html", {"form": form, "titulo": "Entrada de mercadoria",
                                              "botao": "Registrar entrada", "voltar": "produtos"})


@login_required
def ajuste_estoque(request):
    form = AjusteEstoqueForm(request.POST or None)
    if form.is_valid():
        p = form.cleaned_data["produto"]
        mover_estoque(p, form.cleaned_data["contado"] - p.estoque, MovimentoEstoque.AJUSTE, request.user,
                      form.cleaned_data["observacao"] or "Inventário")
        messages.success(request, f"Estoque de {p.nome} ajustado para {p.estoque}.")
        return redirect("ajuste_estoque")
    return render(request, "loja/form.html", {"form": form, "titulo": "Ajuste de estoque (inventário)",
                                              "botao": "Ajustar", "voltar": "produtos"})


@login_required
def historico_estoque(request):
    qs = MovimentoEstoque.objects.select_related("produto", "usuario")
    if request.GET.get("produto"):
        qs = qs.filter(produto_id=request.GET["produto"])
    return render(request, "loja/historico_estoque.html", {"movs": qs[:300]})


# ---------- Clientes ----------

@login_required
def clientes(request):
    q = request.GET.get("q", "")
    qs = Cliente.objects.annotate(
        n_compras=Count("vendas", filter=Q(vendas__status=Venda.FINALIZADA), distinct=True),
        gasto=Sum("vendas__total", filter=Q(vendas__status=Venda.FINALIZADA)))
    if q:
        qs = qs.filter(Q(nome__icontains=q) | Q(telefone__icontains=q) | Q(cpf_cnpj__icontains=q))
    return render(request, "loja/clientes.html", {"clientes": qs, "q": q})


@login_required
def cliente_form(request, pk=None):
    obj = get_object_or_404(Cliente, pk=pk) if pk else None
    form = ClienteForm(request.POST or None, instance=obj)
    if form.is_valid():
        c = form.save()
        messages.success(request, f"{c.nome} salvo.")
        return redirect(request.GET.get("next") or "clientes")
    extra = {}
    if obj:
        extra = {"compras": obj.vendas.all()[:20], "ordens": obj.ordens.all()[:20]}
    return render(request, "loja/form.html", {"form": form, "titulo": obj.nome if obj else "Novo cliente",
                                              "voltar": "clientes", **extra})


# ---------- Ordens de serviço ----------

@login_required
def ordens(request):
    status = request.GET.get("status", "andamento")
    qs = OrdemServico.objects.select_related("cliente", "tecnico")
    if status == "andamento":
        qs = qs.exclude(status__in=[OrdemServico.ENTREGUE, OrdemServico.RECUSADA])
    elif status:
        qs = qs.filter(status=status)
    q = request.GET.get("q", "")
    if q:
        qs = qs.filter(Q(cliente__nome__icontains=q) | Q(equipamento__icontains=q) | Q(numero__icontains=q)
                       | Q(numero_serie__icontains=q))
    return render(request, "loja/ordens.html", {"ordens": qs[:300], "status": status, "q": q,
                                                "STATUS": OrdemServico.STATUS, "hoje": timezone.localdate()})


@login_required
def os_form(request, pk=None):
    obj = get_object_or_404(OrdemServico, pk=pk) if pk else None
    form = OrdemServicoForm(request.POST or None, instance=obj,
                            initial=None if obj else _ini({"cliente": request.GET.get("cliente"), "tecnico": request.user.pk}))
    if form.is_valid():
        o = form.save()
        messages.success(request, f"OS {o.numero} salva.")
        if obj is None:
            return redirect("os_imprimir", pk=o.pk)
        return redirect("ordens")
    return render(request, "loja/form.html", {"form": form, "voltar": "ordens", "os": obj,
                                              "item_form": ItemEstoqueForm(),
                                              "pecas": obj.pecas.select_related("produto") if obj else [],
                                              "titulo": f"OS {obj.numero}" if obj else "Nova ordem de serviço"})


@login_required
@require_POST
def os_avancar(request, pk):
    o = get_object_or_404(OrdemServico, pk=pk)
    if o.proximo_status:
        o.status = o.proximo_status
        o.save()
    return redirect(request.POST.get("next") or "ordens")


@login_required
def os_imprimir(request, pk):
    return render(request, "loja/os_imprimir.html", {"o": get_object_or_404(OrdemServico, pk=pk)})


# ---------- Relatórios ----------

@gerente
def relatorios(request):
    hoje = timezone.localdate()
    de = date.fromisoformat(request.GET["de"]) if request.GET.get("de") else hoje.replace(day=1)
    ate = date.fromisoformat(request.GET["ate"]) if request.GET.get("ate") else hoje
    vendas = Venda.objects.filter(status=Venda.FINALIZADA, data__gte=_dia(de), data__lt=_dia(ate + timedelta(days=1)))
    itens = ItemVenda.objects.filter(venda__in=vendas)
    fat = vendas.aggregate(t=Sum("total"), d=Sum("desconto"))
    faturamento = fat["t"] or Decimal(0)
    custo = itens.aggregate(c=Sum(F("custo_unitario") * F("quantidade")))["c"] or Decimal(0)
    formas = dict(Venda.FORMAS)
    por_forma = [(formas[r["forma_pagamento"]], r["t"]) for r in
                 vendas.values("forma_pagamento").annotate(t=Sum("total")).order_by("-t")]
    top = list(itens.values("descricao").annotate(q=Sum("quantidade"), t=Sum(F("preco_unitario") * F("quantidade")))
               .order_by("-t")[:10])
    por_vendedor = list(vendas.values("vendedor__username").annotate(t=Sum("total"), n=Count("id")).order_by("-t"))
    os_ent = OrdemServico.objects.filter(entregue_em__gte=_dia(de), entregue_em__lt=_dia(ate + timedelta(days=1)))
    os_total = sum((o.total for o in os_ent), Decimal(0))
    serv = Atendimento.objects.filter(concluido_em__gte=_dia(de), concluido_em__lt=_dia(ate + timedelta(days=1)))
    serv_total = sum((a.total for a in serv), Decimal(0))
    tipos = dict(Atendimento.TIPOS)
    por_tipo = {}
    for a in serv:
        por_tipo[tipos[a.tipo]] = por_tipo.get(tipos[a.tipo], Decimal(0)) + a.total
    from .models import Contrato
    recorrente = Contrato.objects.filter(ativo=True).aggregate(t=Sum("valor_mensal"))["t"] or Decimal(0)
    estoque_custo = Produto.objects.filter(servico=False, estoque__gt=0).aggregate(
        t=Sum(F("custo") * F("estoque")))["t"] or Decimal(0)

    def com_barra(linhas, idx):
        m = max([l[idx] for l in linhas] or [1]) or 1
        return [(*l, round(float(l[idx]) / float(m) * 100)) for l in linhas]

    return render(request, "loja/relatorios.html", {
        "de": de, "ate": ate, "faturamento": faturamento, "n_vendas": vendas.count(),
        "descontos": fat["d"] or 0, "lucro": faturamento - custo, "custo": custo,
        "por_forma": com_barra(por_forma, 1),
        "top": com_barra([(t["descricao"], t["q"], t["t"]) for t in top], 2),
        "por_vendedor": por_vendedor, "os_n": os_ent.count(), "os_total": os_total,
        "estoque_custo": estoque_custo, "serv_n": serv.count(), "serv_total": serv_total,
        "por_tipo": com_barra(sorted(por_tipo.items(), key=lambda x: -x[1]), 1), "recorrente": recorrente,
    })
