"""Telas da entrada de mercadoria pela nota fiscal e da configuração de preços."""
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import notas
from .models import (Configuracao, ItemNotaEntrada, MargemCategoria, NotaEntrada, Produto, margem_de, margens_para,
                     preco_sugerido)

gerente = user_passes_test(lambda u: u.is_staff)


@login_required
def notas_lista(request):
    return render(request, "loja/notas.html", {"notas": NotaEntrada.objects.select_related("fornecedor")[:200]})


@login_required
def nota_importar(request):
    if request.method == "POST":
        try:
            if request.FILES.get("xml"):
                arq = request.FILES["xml"]
                if arq.size > 5 * 1024 * 1024:
                    raise notas.ErroNota("Arquivo grande demais para um XML de nota.")
                nota = notas.criar_nota(notas.ler_xml(arq.read()), request.user)
            elif request.POST.get("chave"):
                nota = notas.baixar_pela_chave(request.POST["chave"], request.user)
            else:
                raise notas.ErroNota("Envie o arquivo XML ou informe a chave da nota.")
            messages.success(request, f"NF {nota.numero} de {nota.fornecedor} carregada. Confira os itens e os preços.")
            return redirect("nota", pk=nota.pk)
        except notas.ErroNota as e:
            messages.error(request, str(e))
    return render(request, "loja/nota_importar.html")


def _dec(v):
    try:
        return Decimal(str(v).replace(".", "").replace(",", ".")) if "," in str(v) else Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None


@login_required
def nota_conferir(request, pk):
    nota = get_object_or_404(NotaEntrada.objects.select_related("fornecedor"), pk=pk)
    itens = list(nota.itens.select_related("produto"))
    if request.method == "POST" and nota.status == NotaEntrada.RASCUNHO:
        for it in itens:
            p = f"i{it.pk}-"
            acao = request.POST.get(p + "acao")
            if acao in dict(ItemNotaEntrada.ACOES):
                it.acao = acao
            prod = request.POST.get(p + "produto")
            it.produto = Produto.objects.filter(pk=prod).first() if prod else None
            if it.acao == ItemNotaEntrada.VINCULAR and not it.produto:
                it.acao = ItemNotaEntrada.NOVO
            try:
                it.fator = max(1, int(request.POST.get(p + "fator") or 1))
            except ValueError:
                pass
            it.categoria = (request.POST.get(p + "categoria") or "").strip()[:80]
            preco = _dec(request.POST.get(p + "preco") or "")
            it.preco_venda = preco if preco and preco > 0 else None
            it.save()
        if request.POST.get("lancar"):
            try:
                notas.lancar(nota, request.user)
                messages.success(request, f"NF {nota.numero} lançada: estoque, custos e preços atualizados e contas a "
                                          "pagar criadas.")
                return redirect("nota", pk=pk)
            except notas.ErroNota as e:
                messages.error(request, str(e))
        else:
            messages.info(request, "Conferência salva.")
        return redirect("nota", pk=pk)

    linhas = []
    for it in itens:
        alvo, minima = margens_para(it.categoria or (it.produto.categoria if it.produto else ""))
        sugerido = preco_sugerido(it.custo_unitario, alvo) if it.custo_unitario > 0 else None
        atual = it.produto.preco if it.produto else None
        preco = it.preco_venda or sugerido
        linhas.append({"it": it, "alvo": alvo, "minima": minima, "sugerido": sugerido, "atual": atual,
                       "custo_antigo": it.produto.custo if it.produto else None,
                       "margem_atual": margem_de(it.custo_unitario, atual) if atual else None,
                       "preco": preco, "margem": margem_de(it.custo_unitario, preco) if preco else None})
    return render(request, "loja/nota.html", {
        "nota": nota, "linhas": linhas, "ACOES": ItemNotaEntrada.ACOES,
        "produtos": Produto.objects.filter(ativo=True).only("pk", "nome", "codigo"),
        "categorias": sorted({c for c in Produto.objects.values_list("categoria", flat=True) if c}
                             | set(MargemCategoria.objects.values_list("categoria", flat=True))),
        "editavel": nota.status == NotaEntrada.RASCUNHO, "arredondar": Configuracao.atual().arredondar_90,
        "margens_json": {m.categoria.lower(): [str(m.margem), str(m.margem_minima if m.margem_minima is not None else
                                                                   Configuracao.atual().margem_minima)]
                         for m in MargemCategoria.objects.all()},
        "padrao": [str(Configuracao.atual().margem_padrao), str(Configuracao.atual().margem_minima)],
    })


@login_required
@require_POST
def nota_excluir(request, pk):
    nota = get_object_or_404(NotaEntrada, pk=pk, status=NotaEntrada.RASCUNHO)
    nota.delete()
    messages.info(request, "Importação descartada. Nada foi lançado no estoque.")
    return redirect("notas")


class ConfigForm(forms.ModelForm):
    class Meta:
        model = Configuracao
        fields = ["margem_padrao", "margem_minima", "arredondar_90"]


MargensFormSet = forms.modelformset_factory(MargemCategoria, fields=["categoria", "margem", "margem_minima"], extra=3,
                                            can_delete=True)


@gerente
def config_precos(request):
    cfg = Configuracao.atual()
    form = ConfigForm(request.POST or None, instance=cfg)
    fs = MargensFormSet(request.POST or None, queryset=MargemCategoria.objects.all(), prefix="m")
    if request.method == "POST" and form.is_valid() and fs.is_valid():
        form.save()
        fs.save()
        messages.success(request, "Regras de preço salvas.")
        return redirect("config_precos")
    return render(request, "loja/config_precos.html", {"form": form, "fs": fs})


# ---------- Auditoria e cópia de segurança ----------

@gerente
def auditoria(request):
    from .models import Auditoria
    qs = Auditoria.objects.all()
    acao, q = request.GET.get("acao", ""), request.GET.get("q", "")
    if acao:
        qs = qs.filter(acao=acao)
    if q:
        from django.db.models import Q
        qs = qs.filter(Q(usuario_nome__icontains=q) | Q(objeto__icontains=q) | Q(detalhe__icontains=q))
    acoes = Auditoria.objects.values_list("acao", flat=True).distinct().order_by("acao")
    return render(request, "loja/auditoria.html", {"registros": qs[:500], "acao": acao, "q": q, "acoes": acoes})


@gerente
@require_POST
def backup(request):
    """Baixa uma cópia completa dos dados (JSON compactado). Guarde em local seguro."""
    import gzip
    import io

    from django.core.management import call_command
    from django.http import HttpResponse
    from django.utils import timezone

    from .seguranca import auditar
    buf = io.StringIO()
    call_command("dumpdata", exclude=["contenttypes", "auth.permission", "sessions", "admin.logentry"],
                 natural_foreign=True, natural_primary=True, stdout=buf)
    dados = gzip.compress(buf.getvalue().encode())
    auditar("backup_baixado", "", f"{len(dados)} bytes")
    nome = f"backup-loja-{timezone.localtime():%Y-%m-%d-%H%M}.json.gz"
    resp = HttpResponse(dados, content_type="application/gzip")
    resp["Content-Disposition"] = f'attachment; filename="{nome}"'
    return resp
