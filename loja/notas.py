"""Entrada de mercadoria pela NF-e do fornecedor.

Dois caminhos:
- importar o arquivo XML que o fornecedor envia por e-mail;
- bipar/digitar a chave de 44 dígitos do DANFE e baixar o XML pela Focus NFe
  (NF-e recebidas, com o certificado A1 da loja já cadastrado lá).
"""
import re
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

import requests
from defusedxml import ElementTree as ET
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .fiscal import URLS, so_digitos
from .models import (Fornecedor, ItemNotaEntrada, Lancamento, MovimentoEstoque, NotaEntrada, Produto,
                     ProdutoFornecedor, margens_para, mover_estoque, preco_sugerido)

NS = "{http://www.portalfiscal.inf.br/nfe}"
D0 = Decimal("0")


class ErroNota(Exception):
    pass


def chave_valida(chave):
    chave = so_digitos(chave)
    if len(chave) != 44:
        return False
    pesos, soma = [2, 3, 4, 5, 6, 7, 8, 9], 0
    for i, d in enumerate(reversed(chave[:43])):
        soma += int(d) * pesos[i % 8]
    dv = 11 - soma % 11
    return int(chave[43]) == (0 if dv >= 10 else dv)


def _t(el, caminho, padrao=""):
    if el is None:
        return padrao
    achado = el.find(_ns(caminho))
    return achado.text.strip() if achado is not None and achado.text else padrao


def _ns(caminho):
    return "/".join(NS + p if p not in (".", "..") and not p.startswith("*") else p for p in caminho.split("/"))


def _d(el, caminho):
    v = _t(el, caminho)
    return Decimal(v) if v else D0


def _soma(el, padrao):
    """Soma todos os elementos `padrao` em qualquer nível abaixo de el (ex.: vICMSST)."""
    return sum((Decimal(x.text) for x in el.iter(NS + padrao) if x.text), D0)


def ler_xml(conteudo):
    """Lê o XML da NF-e e devolve um dicionário com cabeçalho, itens e duplicatas."""
    if isinstance(conteudo, bytes):
        conteudo = conteudo.decode("utf-8", errors="replace")
    conteudo = conteudo.lstrip("﻿").strip()
    try:
        raiz = ET.fromstring(conteudo.encode("utf-8"))
    except Exception as e:
        raise ErroNota(f"Arquivo não é um XML de NF-e válido ({e}).")
    inf = raiz.find(f".//{NS}infNFe")
    if inf is None:
        raise ErroNota("Não encontrei a NF-e dentro do arquivo. Use o XML da nota (não o PDF do DANFE).")
    chave = so_digitos(inf.get("Id", ""))
    ide, emit, dest = inf.find(NS + "ide"), inf.find(NS + "emit"), inf.find(NS + "dest")
    if _t(ide, "mod") not in ("55", ""):
        raise ErroNota("Esta nota não é uma NF-e modelo 55.")
    tot = inf.find(f"{NS}total/{NS}ICMSTot")
    emissao = _t(ide, "dhEmi") or _t(ide, "dEmi")
    itens = []
    for det in inf.findall(NS + "det"):
        prod, imp = det.find(NS + "prod"), det.find(NS + "imposto")
        ean = _t(prod, "cEAN")
        ean = ean if ean.isdigit() else (_t(prod, "cEANTrib") if _t(prod, "cEANTrib").isdigit() else "")
        extras = (_d(prod, "vFrete") + _d(prod, "vSeg") + _d(prod, "vOutro") - _d(prod, "vDesc")
                  + (_soma(imp.find(NS + "IPI"), "vIPI") if imp is not None and imp.find(NS + "IPI") is not None else D0)
                  + (_soma(imp.find(NS + "ICMS"), "vICMSST") if imp is not None and imp.find(NS + "ICMS") is not None else D0))
        itens.append({"n_item": int(det.get("nItem", len(itens) + 1)), "codigo_fornecedor": _t(prod, "cProd"),
                      "ean": ean, "descricao": _t(prod, "xProd")[:250], "ncm": _t(prod, "NCM"),
                      "cfop": _t(prod, "CFOP"), "unidade": _t(prod, "uCom")[:6],
                      "quantidade": _d(prod, "qCom"), "valor_unitario": _d(prod, "vUnCom"),
                      "valor_produto": _d(prod, "vProd"), "valor_extras": extras})
    if not itens:
        raise ErroNota("A nota não tem itens.")
    cab = {k: _d(tot, k) for k in ("vProd", "vFrete", "vIPI", "vST", "vDesc", "vOutro", "vSeg", "vNF")}
    # Se a nota só traz frete/IPI/ST no total (sem rateio por item), rateia a diferença pelo valor dos produtos
    extras_total = cab["vFrete"] + cab["vSeg"] + cab["vOutro"] + cab["vIPI"] + cab["vST"] - cab["vDesc"]
    falta = extras_total - sum(i["valor_extras"] for i in itens)
    if abs(falta) >= Decimal("0.01"):
        base = sum(i["valor_produto"] for i in itens) or Decimal(1)
        acumulado = D0
        for n, i in enumerate(itens):
            parte = falta - acumulado if n == len(itens) - 1 else (falta * i["valor_produto"] / base).quantize(
                Decimal("0.01"), ROUND_HALF_UP)
            i["valor_extras"] += parte
            acumulado += parte
    dups = [{"numero": _t(d, "nDup"), "vencimento": _t(d, "dVenc"), "valor": _t(d, "vDup")}
            for d in inf.findall(f"{NS}cobr/{NS}dup")]
    end = emit.find(NS + "enderEmit") if emit is not None else None
    return {
        "chave": chave, "numero": _t(ide, "nNF"), "serie": _t(ide, "serie"),
        "emissao": datetime.fromisoformat(emissao) if "T" in emissao else (
            timezone.make_aware(datetime.fromisoformat(emissao)) if emissao else None),
        "emitente": {"cnpj": _t(emit, "CNPJ") or _t(emit, "CPF"), "nome": _t(emit, "xNome"),
                     "fantasia": _t(emit, "xFant"), "fone": _t(end, "fone"),
                     "endereco": ", ".join(filter(None, [_t(end, "xLgr"), _t(end, "nro"), _t(end, "xBairro"),
                                                         f"{_t(end, 'xMun')}/{_t(end, 'UF')}".strip("/")]))},
        "destinatario_cnpj": _t(dest, "CNPJ") or _t(dest, "CPF"),
        "totais": cab, "itens": itens, "duplicatas": dups, "xml": conteudo,
    }


def _formatar_cnpj(c):
    c = so_digitos(c)
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if len(c) == 14 else c


def _achar_produto(fornecedor, item):
    """Procura o produto: 1) código já usado com esse fornecedor, 2) EAN, 3) código interno igual ao EAN."""
    pf = ProdutoFornecedor.objects.filter(fornecedor=fornecedor, codigo=item["codigo_fornecedor"]).select_related(
        "produto").first()
    if pf:
        return pf.produto, pf.fator
    if item["ean"]:
        p = Produto.objects.filter(ean=item["ean"]).first() or Produto.objects.filter(codigo=item["ean"]).first()
        if p:
            return p, 1
    return None, 1


@transaction.atomic
def criar_nota(dados, usuario, origem="xml"):
    if NotaEntrada.objects.filter(chave=dados["chave"]).exists():
        nota = NotaEntrada.objects.get(chave=dados["chave"])
        raise ErroNota(f"Esta nota já foi importada (NF {nota.numero}, {nota.get_status_display().lower()}).")
    em = dados["emitente"]
    cnpj_fmt = _formatar_cnpj(em["cnpj"])
    fornecedor = (Fornecedor.objects.filter(cnpj__in=[cnpj_fmt, so_digitos(em["cnpj"])]).first()
                  or Fornecedor.objects.create(nome=em["fantasia"] or em["nome"], cnpj=cnpj_fmt, telefone=em["fone"],
                                               observacoes=f"{em['nome']}\n{em['endereco']}".strip()))
    avisos = []
    loja = so_digitos(settings.LOJA_CNPJ)
    if loja and dados["destinatario_cnpj"] and so_digitos(dados["destinatario_cnpj"]) != loja:
        avisos.append(f"Atenção: a nota foi emitida para outro CNPJ ({_formatar_cnpj(dados['destinatario_cnpj'])}).")
    t = dados["totais"]
    nota = NotaEntrada.objects.create(
        chave=dados["chave"], numero=dados["numero"], serie=dados["serie"], emissao=dados["emissao"],
        fornecedor=fornecedor, valor_produtos=t["vProd"], valor_frete=t["vFrete"], valor_ipi=t["vIPI"],
        valor_st=t["vST"], valor_desconto=t["vDesc"], valor_outros=t["vOutro"] + t["vSeg"], valor_total=t["vNF"],
        duplicatas=dados["duplicatas"], xml=dados["xml"], origem=origem, aviso="\n".join(avisos), usuario=usuario)
    for i in dados["itens"]:
        produto, fator = _achar_produto(fornecedor, i)
        item = ItemNotaEntrada(nota=nota, produto=produto, fator=fator,
                               acao=ItemNotaEntrada.VINCULAR if produto else ItemNotaEntrada.NOVO,
                               categoria=produto.categoria if produto else "", **i)
        item.preco_venda = sugerir_preco(item)
        item.save()
    return nota


def sugerir_preco(item):
    margem, _ = margens_para(item.categoria)
    if item.custo_unitario <= 0:
        return item.produto.preco if item.produto else None
    return preco_sugerido(item.custo_unitario, margem)


def baixar_pela_chave(chave, usuario):
    """Baixa o XML de uma NF-e emitida contra o CNPJ da loja, pela Focus NFe."""
    chave = so_digitos(chave)
    if not chave_valida(chave):
        raise ErroNota("Chave inválida. Confira os 44 números do DANFE.")
    if NotaEntrada.objects.filter(chave=chave).exists():
        nota = NotaEntrada.objects.get(chave=chave)
        raise ErroNota(f"Esta nota já foi importada (NF {nota.numero}).")
    if not settings.FOCUS_NFE_TOKEN:
        raise ErroNota("A busca pela chave precisa do emissor (Focus NFe) configurado com o certificado digital. "
                       "Enquanto isso, importe o arquivo XML que o fornecedor envia por e-mail.")
    base, auth = URLS[settings.FOCUS_NFE_AMBIENTE], (settings.FOCUS_NFE_TOKEN, "")
    try:
        r = requests.get(f"{base}/v2/nfes_recebidas/{chave}.xml", auth=auth, timeout=40)
        if r.status_code == 200 and r.text.lstrip().startswith("<"):
            return criar_nota(ler_xml(r.content), usuario, origem="chave")
        # A Sefaz só libera o XML completo depois da "ciência da operação"
        m = requests.post(f"{base}/v2/nfes_recebidas/{chave}/manifesto", json={"tipo": "ciencia"}, auth=auth,
                          timeout=40)
        r = requests.get(f"{base}/v2/nfes_recebidas/{chave}.xml", auth=auth, timeout=40)
        if r.status_code == 200 and r.text.lstrip().startswith("<"):
            return criar_nota(ler_xml(r.content), usuario, origem="chave")
    except requests.RequestException as e:
        raise ErroNota(f"Falha de comunicação com o emissor: {e}")
    detalhe = ""
    try:
        detalhe = (m.json() or {}).get("mensagem", "")
    except Exception:
        pass
    raise ErroNota("A nota ainda não está disponível. Já registrei a ciência da operação na Sefaz; "
                   "o XML costuma ser liberado em alguns minutos. Tente de novo mais tarde. " + detalhe)


@transaction.atomic
def lancar(nota, usuario):
    """Dá entrada no estoque, atualiza custos e preços, guarda os vínculos e lança as contas a pagar."""
    if nota.status == NotaEntrada.LANCADA:
        raise ErroNota("Esta nota já foi lançada.")
    for item in nota.itens.select_related("produto"):
        if item.acao == ItemNotaEntrada.IGNORAR:
            continue
        if item.acao == ItemNotaEntrada.NOVO:
            codigo = item.ean or f"F{nota.fornecedor_id}-{item.codigo_fornecedor}"
            while Produto.objects.filter(codigo=codigo).exists():
                codigo += "-1"
            produto = Produto.objects.create(
                codigo=codigo, ean=item.ean, nome=item.descricao[:200], categoria=item.categoria,
                custo=item.custo_unitario, preco=item.preco_venda or sugerir_preco(item) or item.custo_unitario,
                estoque=0, ncm=item.ncm, unidade="UN", fornecedor=nota.fornecedor)
        else:
            produto = item.produto
            if produto is None:
                raise ErroNota(f"Item {item.n_item}: escolha o produto ou marque para cadastrar novo.")
            produto.custo = item.custo_unitario
            if item.preco_venda:
                produto.preco = item.preco_venda
            if item.ean and not produto.ean:
                produto.ean = item.ean
            if item.ncm and not produto.ncm:
                produto.ncm = item.ncm
            if item.categoria and not produto.categoria:
                produto.categoria = item.categoria
            produto.fornecedor = produto.fornecedor or nota.fornecedor
            produto.save()
        ProdutoFornecedor.objects.update_or_create(fornecedor=nota.fornecedor, codigo=item.codigo_fornecedor,
                                                   defaults={"produto": produto, "fator": item.fator})
        item.produto = produto
        item.save(update_fields=["produto"])
        if produto.servico:
            continue
        mover_estoque(produto, item.quantidade_estoque, MovimentoEstoque.ENTRADA, usuario,
                      f"NF {nota.numero} · {nota.fornecedor}", item.custo_unitario)
    if nota.duplicatas:
        for d in nota.duplicatas:
            Lancamento.objects.create(
                tipo=Lancamento.PAGAR, descricao=f"NF {nota.numero} · parcela {d['numero'] or '1'}",
                categoria="Fornecedores", fornecedor=nota.fornecedor, valor=Decimal(d["valor"] or 0),
                vencimento=datetime.strptime(d["vencimento"], "%Y-%m-%d").date() if d["vencimento"] else
                timezone.localdate())
    elif nota.valor_total:
        Lancamento.objects.create(tipo=Lancamento.PAGAR, descricao=f"NF {nota.numero}", categoria="Fornecedores",
                                  fornecedor=nota.fornecedor, valor=nota.valor_total, vencimento=timezone.localdate(),
                                  observacoes="A nota não trazia duplicatas. Ajuste o vencimento se for a prazo.")
    nota.status = NotaEntrada.LANCADA
    nota.lancada_em = timezone.now()
    nota.save(update_fields=["status", "lancada_em"])
    return nota
