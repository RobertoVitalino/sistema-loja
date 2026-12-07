"""Orçamentos, serviços em campo, contratos, fornecedores, financeiro, garantia e peças de OS."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (AtendimentoForm, ContratoForm, FornecedorForm, ItemEstoqueForm, ItensOrcamentoFormSet,
                    LancamentoForm, OrcamentoForm)
from .models import (Atendimento, Cliente, Contrato, Fornecedor, ItemVenda, Lancamento, MaterialAtendimento,
                     MovimentoEstoque, Orcamento, OrdemServico, PecaOS, Venda, mover_estoque)

gerente = user_passes_test(lambda u: u.is_staff)


def _ini(d):
    """Valores iniciais só para cadastro novo, sem os vazios."""
    return {k: v for k, v in d.items() if v not in (None, "")}


def _salvar_simples(request, form, nome, destino):
    if form.is_valid():
        obj = form.save()
        messages.success(request, f"{nome} salvo.")
        return obj, redirect(destino)
    return None, None


# ---------- Fornecedores ----------

@login_required
def fornecedores(request):
    q = request.GET.get("q", "")
    qs = Fornecedor.objects.all()
    if q:
        qs = qs.filter(Q(nome__icontains=q) | Q(cnpj__icontains=q) | Q(contato__icontains=q))
    return render(request, "loja/fornecedores.html", {"fornecedores": qs, "q": q})


@login_required
def fornecedor_form(request, pk=None):
    obj = get_object_or_404(Fornecedor, pk=pk) if pk else None
    form = FornecedorForm(request.POST or None, instance=obj)
    _, r = _salvar_simples(request, form, "Fornecedor", "fornecedores")
    return r or render(request, "loja/form.html", {"form": form, "voltar": "fornecedores",
                                                   "titulo": obj.nome if obj else "Novo fornecedor"})


# ---------- Orçamentos ----------

@login_required
def orcamentos(request):
    status = request.GET.get("status", "")
    qs = Orcamento.objects.select_related("cliente").prefetch_related("itens")
    if status:
        qs = qs.filter(status=status)
    return render(request, "loja/orcamentos.html", {"orcamentos": qs[:300], "status": status,
                                                    "STATUS": Orcamento.STATUS, "hoje": timezone.localdate()})


@login_required
def orcamento_form(request, pk=None):
    obj = get_object_or_404(Orcamento, pk=pk) if pk else Orcamento(vendedor=request.user)
    form = OrcamentoForm(request.POST or None, instance=obj, initial=None if pk else _ini({"cliente": request.GET.get("cliente")}))
    fs = ItensOrcamentoFormSet(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid() and fs.is_valid():
        with transaction.atomic():
            o = form.save()
            fs.instance = o
            fs.save()
        messages.success(request, f"Orçamento {o.numero} salvo.")
        return redirect("orcamento_imprimir", pk=o.pk)
    return render(request, "loja/orcamento_form.html", {"form": form, "fs": fs, "o": obj if pk else None})


@login_required
def orcamento_imprimir(request, pk):
    o = get_object_or_404(Orcamento.objects.select_related("cliente"), pk=pk)
    return render(request, "loja/orcamento_imprimir.html", {"o": o, "itens": o.itens.all()})


@login_required
@require_POST
def orcamento_converter(request, pk):
    o = get_object_or_404(Orcamento, pk=pk)
    destino = request.POST.get("destino")
    if destino == "venda":
        return redirect(reverse("pdv") + f"?orcamento={o.pk}")
    if destino == "servico":
        with transaction.atomic():
            a = Atendimento.objects.create(
                cliente=o.cliente, orcamento=o, descricao=o.titulo + "\n" + o.condicoes,
                endereco=o.cliente.endereco, agendado_para=timezone.now() + timedelta(days=1),
                valor_servico=sum((i.total for i in o.itens.all() if not i.produto or i.produto.servico), Decimal(0)))
            for i in o.itens.select_related("produto"):
                if i.produto and not i.produto.servico:
                    q = int(i.quantidade)
                    MaterialAtendimento.objects.create(atendimento=a, produto=i.produto, quantidade=q,
                                                       preco_unitario=i.preco_unitario)
                    mover_estoque(i.produto, -q, MovimentoEstoque.OS, request.user, f"Serviço {a.numero}")
            o.status = Orcamento.CONVERTIDO
            o.save(update_fields=["status"])
        messages.success(request, f"Serviço {a.numero} criado. Ajuste a data e os técnicos.")
        return redirect("atendimento", pk=a.pk)
    if destino == "os":
        os_ = OrdemServico.objects.create(cliente=o.cliente, equipamento=o.titulo, defeito=o.condicoes or o.titulo,
                                          status=OrdemServico.APROVADA, tecnico=request.user)
        o.status = Orcamento.CONVERTIDO
        o.save(update_fields=["status"])
        return redirect("os", pk=os_.pk)
    return redirect("orcamento", pk=pk)


# ---------- Serviços em campo ----------

@login_required
def atendimentos(request):
    status = request.GET.get("status", "abertos")
    qs = Atendimento.objects.select_related("cliente").prefetch_related("tecnicos")
    if status == "abertos":
        qs = qs.filter(status__in=[Atendimento.AGENDADO, Atendimento.EXECUCAO]).order_by("agendado_para")
    elif status:
        qs = qs.filter(status=status)
    q = request.GET.get("q", "")
    if q:
        qs = qs.filter(Q(cliente__nome__icontains=q) | Q(endereco__icontains=q) | Q(descricao__icontains=q))
    return render(request, "loja/atendimentos.html", {"atendimentos": qs[:300], "status": status, "q": q,
                                                      "STATUS": Atendimento.STATUS})


@login_required
def agenda(request):
    from django.contrib.auth import get_user_model
    hoje = timezone.localdate()
    ini = date.fromisoformat(request.GET["semana"]) if request.GET.get("semana") else hoje - timedelta(days=hoje.weekday())
    tz = timezone.get_current_timezone()
    qs = (Atendimento.objects.filter(agendado_para__gte=datetime.combine(ini, time.min, tz),
                                     agendado_para__lt=datetime.combine(ini + timedelta(days=7), time.min, tz))
          .exclude(status=Atendimento.CANCELADO).select_related("cliente").prefetch_related("tecnicos")
          .order_by("agendado_para"))
    tec = request.GET.get("tecnico")
    if tec:
        qs = qs.filter(tecnicos__id=tec)
    dias = []
    for n in range(7):
        d = ini + timedelta(days=n)
        dias.append((d, [a for a in qs if timezone.localtime(a.agendado_para).date() == d]))
    nomes = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
    return render(request, "loja/agenda.html", {
        "dias": [(d, nomes[d.weekday()], l) for d, l in dias], "ini": ini, "hoje": hoje,
        "ant": ini - timedelta(days=7), "prox": ini + timedelta(days=7),
        "tecnicos": get_user_model().objects.filter(is_active=True), "tec": tec or ""})


@login_required
def atendimento_form(request, pk=None):
    obj = get_object_or_404(Atendimento, pk=pk) if pk else None
    inicial = {"cliente": request.GET.get("cliente"), "contrato": request.GET.get("contrato"),
               "tecnicos": [request.user.pk]}
    if request.GET.get("data"):
        inicial["agendado_para"] = f"{request.GET['data']}T08:00"
    form = AtendimentoForm(request.POST or None, instance=obj, initial=None if obj else _ini(inicial))
    if form.is_valid():
        a = form.save(commit=False)
        if not a.endereco:
            a.endereco = a.cliente.endereco
        a.save()
        form.save_m2m()
        messages.success(request, f"Serviço {a.numero} salvo.")
        return redirect("atendimento", pk=a.pk)
    return render(request, "loja/atendimento.html", {"form": form, "a": obj, "item_form": ItemEstoqueForm(),
                                                     "materiais": obj.materiais.select_related("produto") if obj else []})


@login_required
def atendimento_imprimir(request, pk):
    a = get_object_or_404(Atendimento.objects.select_related("cliente"), pk=pk)
    return render(request, "loja/atendimento_imprimir.html", {"a": a, "materiais": a.materiais.select_related("produto")})


@login_required
@require_POST
def atendimento_status(request, pk):
    a = get_object_or_404(Atendimento, pk=pk)
    novo = request.POST.get("status")
    if novo in dict(Atendimento.STATUS):
        a.status = novo
        a.save()
    return redirect(request.POST.get("next") or reverse("atendimento", args=[pk]))


# ---------- Peças/materiais do estoque (OS e serviço em campo) ----------

def _add_item(request, model, pai_campo, pai, tipo_mov, rotulo):
    form = ItemEstoqueForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Escolha o produto e a quantidade.")
        return
    p, q = form.cleaned_data["produto"], form.cleaned_data["quantidade"]
    if not p.servico and q > p.estoque:
        messages.error(request, f"Só há {p.estoque} de {p.nome} em estoque.")
        return
    preco = form.cleaned_data["preco_unitario"]
    with transaction.atomic():
        model.objects.create(**{pai_campo: pai}, produto=p, quantidade=q,
                             preco_unitario=p.preco if preco is None else preco,
                             numero_serie=form.cleaned_data["numero_serie"])
        mover_estoque(p, -q, tipo_mov, request.user, rotulo)


@login_required
@require_POST
def atendimento_material(request, pk):
    a = get_object_or_404(Atendimento, pk=pk)
    if request.POST.get("remover"):
        m = get_object_or_404(MaterialAtendimento, pk=request.POST["remover"], atendimento=a)
        with transaction.atomic():
            mover_estoque(m.produto, m.quantidade, MovimentoEstoque.ESTORNO, request.user, f"Devolvido do serviço {a.numero}")
            m.delete()
    else:
        _add_item(request, MaterialAtendimento, "atendimento", a, MovimentoEstoque.OS, f"Serviço {a.numero}")
    return redirect("atendimento", pk=pk)


@login_required
@require_POST
def os_peca(request, pk):
    o = get_object_or_404(OrdemServico, pk=pk)
    if request.POST.get("remover"):
        p = get_object_or_404(PecaOS, pk=request.POST["remover"], os=o)
        with transaction.atomic():
            mover_estoque(p.produto, p.quantidade, MovimentoEstoque.ESTORNO, request.user, f"Devolvido da OS {o.numero}")
            p.delete()
    else:
        _add_item(request, PecaOS, "os", o, MovimentoEstoque.OS, f"OS {o.numero}")
    o.recalcular_pecas()
    return redirect("os", pk=pk)


# ---------- Contratos ----------

@login_required
def contratos(request):
    hoje = timezone.localdate()
    qs = Contrato.objects.select_related("cliente")
    if not request.GET.get("todos"):
        qs = qs.filter(ativo=True)
    lista = [(c, c.visitas_no_mes(hoje.year, hoje.month)) for c in qs]
    total = sum((c.valor_mensal for c, _ in lista if c.ativo), Decimal(0))
    return render(request, "loja/contratos.html", {"lista": lista, "total": total, "hoje": hoje})


@login_required
def contrato_form(request, pk=None):
    obj = get_object_or_404(Contrato, pk=pk) if pk else None
    form = ContratoForm(request.POST or None, instance=obj, initial=None if obj else _ini({"cliente": request.GET.get("cliente")}))
    _, r = _salvar_simples(request, form, "Contrato", "contratos")
    extra = {}
    if obj:
        extra = {"atendimentos_contrato": obj.atendimentos.all()[:20],
                 "lancamentos_contrato": Lancamento.objects.filter(contrato=obj)[:24]}
    return r or render(request, "loja/form.html", {"form": form, "voltar": "contratos", "contrato": obj,
                                                   "titulo": str(obj) if obj else "Novo contrato", **extra})


@gerente
@require_POST
def gerar_mensalidades(request):
    hoje = timezone.localdate()
    n = Contrato.gerar_mensalidades(hoje.year, hoje.month)
    messages.success(request, f"{n} mensalidade(s) de {hoje:%m/%Y} gerada(s) em Contas a receber.")
    return redirect("financeiro")


# ---------- Financeiro ----------

@gerente
def financeiro(request):
    hoje = timezone.localdate()
    tipo = request.GET.get("tipo", "")
    situacao = request.GET.get("situacao", "abertos")
    qs = Lancamento.objects.select_related("cliente", "fornecedor")
    if tipo:
        qs = qs.filter(tipo=tipo)
    if situacao == "abertos":
        qs = qs.filter(pago_em__isnull=True)
    elif situacao == "pagos":
        qs = qs.filter(pago_em__isnull=False).order_by("-pago_em")
    abertos = Lancamento.objects.filter(pago_em__isnull=True)
    soma = lambda q: q.aggregate(t=Sum("valor"))["t"] or Decimal(0)
    ini_mes = hoje.replace(day=1)
    tz = timezone.get_current_timezone()
    vendas_mes = Venda.objects.filter(status=Venda.FINALIZADA, data__gte=datetime.combine(ini_mes, time.min, tz)
                                      ).aggregate(t=Sum("total"))["t"] or Decimal(0)
    recebido_mes = soma(Lancamento.objects.filter(tipo="receber", pago_em__gte=ini_mes))
    pago_mes = soma(Lancamento.objects.filter(tipo="pagar", pago_em__gte=ini_mes))
    return render(request, "loja/financeiro.html", {
        "lancs": qs[:300], "tipo": tipo, "situacao": situacao, "hoje": hoje,
        "a_receber": soma(abertos.filter(tipo="receber")), "a_pagar": soma(abertos.filter(tipo="pagar")),
        "atrasado_receber": soma(abertos.filter(tipo="receber", vencimento__lt=hoje)),
        "atrasado_pagar": soma(abertos.filter(tipo="pagar", vencimento__lt=hoje)),
        "vendas_mes": vendas_mes, "entradas_mes": vendas_mes + recebido_mes, "recebido_mes": recebido_mes, "pago_mes": pago_mes,
        "saldo_mes": vendas_mes + recebido_mes - pago_mes})


@gerente
def lancamento_form(request, pk=None):
    obj = get_object_or_404(Lancamento, pk=pk) if pk else None
    form = LancamentoForm(request.POST or None, instance=obj, initial=None if obj else _ini({"tipo": request.GET.get("tipo", "pagar")}))
    _, r = _salvar_simples(request, form, "Lançamento", "financeiro")
    return r or render(request, "loja/form.html", {"form": form, "voltar": "financeiro",
                                                   "titulo": obj.descricao if obj else "Novo lançamento"})


@gerente
@require_POST
def lancamento_baixar(request, pk):
    lanc = get_object_or_404(Lancamento, pk=pk)
    lanc.pago_em = timezone.localdate()
    if request.POST.get("forma"):
        lanc.forma_pagamento = request.POST["forma"]
    lanc.save()
    messages.success(request, f"{lanc.descricao}: baixado.")
    return redirect(request.POST.get("next") or "financeiro")


# ---------- Garantia ----------

@login_required
def garantia(request):
    q = request.GET.get("q", "").strip()
    vendas, materiais, ordens, servicos = [], [], [], []
    if q:
        vendas = ItemVenda.objects.filter(Q(numero_serie__icontains=q) | Q(venda__cliente__nome__icontains=q) |
                                          Q(venda__cpf_na_nota__icontains=q) | Q(venda__id=q if q.isdigit() else 0)
                                          ).exclude(venda__status=Venda.CANCELADA).select_related("venda", "venda__cliente")[:100]
        materiais = MaterialAtendimento.objects.filter(Q(numero_serie__icontains=q) |
                                                       Q(atendimento__cliente__nome__icontains=q)
                                                       ).select_related("atendimento", "atendimento__cliente", "produto")[:100]
        ordens = OrdemServico.objects.filter(Q(numero_serie__icontains=q) | Q(cliente__nome__icontains=q),
                                             status=OrdemServico.ENTREGUE).select_related("cliente")[:100]
        servicos = Atendimento.objects.filter(cliente__nome__icontains=q, status=Atendimento.CONCLUIDO
                                              ).select_related("cliente")[:100]
    return render(request, "loja/garantia.html", {"q": q, "vendas": vendas, "materiais": materiais,
                                                  "ordens": ordens, "servicos": servicos,
                                                  "hoje": timezone.localdate()})
