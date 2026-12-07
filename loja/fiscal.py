"""Emissão de NFC-e pela API da Focus NFe (https://doc.focusnfe.com.br).

Antes de usar em produção:
1. Contratar a Focus NFe, cadastrar a empresa e enviar o certificado digital A1.
2. Pedir ao contador o NCM de cada produto, o CFOP e a situação tributária do ICMS.
3. Testar em homologação (FOCUS_NFE_AMBIENTE=homologacao) e só depois mudar para producao.

Regras que o código já respeita:
- NFC-e (modelo 65) é só para consumidor pessoa física. Venda para CNPJ precisa de NF-e (modelo 55),
  que fica para uma próxima etapa.
- Sem FOCUS_NFE_TOKEN configurado nada é enviado; a venda fica como "Não emitida".
"""
import re
from decimal import Decimal

import requests
from django.conf import settings
from django.utils import timezone

URLS = {"homologacao": "https://homologacao.focusnfe.com.br", "producao": "https://api.focusnfe.com.br"}
# Tabela de meios de pagamento da NFC-e (tPag)
TPAG = {"dinheiro": "01", "credito": "03", "debito": "04", "pix": "17"}
# Simples Nacional sem permissão de crédito. Confirmar com o contador.
CSOSN_PADRAO = "102"


class ErroFiscal(Exception):
    pass


def so_digitos(v):
    return re.sub(r"\D", "", v or "")


def configurado():
    return bool(settings.FOCUS_NFE_TOKEN)


def _url(caminho):
    return URLS[settings.FOCUS_NFE_AMBIENTE] + caminho


def _ref(venda):
    return f"venda-{venda.pk}"


def montar_nfce(venda):
    doc = so_digitos(venda.cpf_na_nota or (venda.cliente.cpf_cnpj if venda.cliente else ""))
    if len(doc) == 14:
        raise ErroFiscal("Cliente com CNPJ: emita NF-e (modelo 55), não NFC-e.")
    itens = list(venda.itens.select_related("produto"))
    # Rateia o desconto da venda entre os itens, como a Sefaz exige
    restante = venda.desconto
    corpo_itens = []
    for n, item in enumerate(itens, start=1):
        bruto = item.preco_unitario * item.quantidade
        if n == len(itens):
            desc = restante
        else:
            desc = (venda.desconto * bruto / venda.subtotal).quantize(Decimal("0.01")) if venda.subtotal else Decimal(0)
            restante -= desc
        p = item.produto
        corpo = {
            "numero_item": n,
            "codigo_produto": p.codigo,
            "descricao": item.descricao,
            "codigo_ncm": p.ncm or "00000000",
            "cfop": p.cfop,
            "unidade_comercial": p.unidade,
            "quantidade_comercial": item.quantidade,
            "valor_unitario_comercial": f"{item.preco_unitario:.2f}",
            "valor_bruto": f"{bruto:.2f}",
            "unidade_tributavel": p.unidade,
            "quantidade_tributavel": item.quantidade,
            "valor_unitario_tributavel": f"{item.preco_unitario:.2f}",
            "icms_origem": 0,
            "icms_situacao_tributaria": CSOSN_PADRAO,
        }
        if desc:
            corpo["valor_desconto"] = f"{desc:.2f}"
        corpo_itens.append(corpo)
    pagamento = {"forma_pagamento": TPAG[venda.forma_pagamento], "valor_pagamento": f"{venda.total:.2f}"}
    if venda.forma_pagamento == "dinheiro" and venda.valor_recebido:
        pagamento["valor_pagamento"] = f"{venda.valor_recebido:.2f}"
    dados = {
        "cnpj_emitente": so_digitos(settings.LOJA_CNPJ),
        "data_emissao": timezone.localtime(venda.data).isoformat(),
        "natureza_operacao": "Venda ao consumidor",
        "presenca_comprador": 1,
        "modalidade_frete": 9,
        "local_destino": 1,
        "items": corpo_itens,
        "formas_pagamento": [pagamento],
    }
    if venda.troco:
        dados["valor_troco"] = f"{venda.troco:.2f}"
    if len(doc) == 11:
        dados["cpf_destinatario"] = doc
    return dados


def emitir_nfce(venda):
    """Envia a NFC-e e grava o resultado na venda. Nunca levanta exceção para o caixa."""
    if not configurado():
        return venda
    try:
        dados = montar_nfce(venda)
        r = requests.post(_url("/v2/nfce"), params={"ref": _ref(venda)}, json=dados,
                          auth=(settings.FOCUS_NFE_TOKEN, ""), timeout=40)
        resp = r.json() if r.content else {}
        status = resp.get("status", "")
        if status == "autorizado":
            venda.nf_status = "autorizada"
            venda.nf_chave = resp.get("chave_nfe", "")
            caminho = resp.get("caminho_danfe", "")
            url = _url(caminho) if caminho.startswith("/") else caminho
            venda.nf_url = url if url.startswith("https://") else ""  # só aceita link seguro
            venda.nf_mensagem = resp.get("mensagem_sefaz", "")
        elif status in ("processando_autorizacao", ""):
            venda.nf_status = "processando" if r.ok else "erro"
            venda.nf_mensagem = resp.get("mensagem", "") or r.text[:500]
        else:
            venda.nf_status = "erro"
            venda.nf_mensagem = resp.get("mensagem_sefaz") or resp.get("mensagem") or r.text[:500]
    except ErroFiscal as e:
        venda.nf_status = "erro"
        venda.nf_mensagem = str(e)
    except (requests.RequestException, ValueError) as e:
        venda.nf_status = "erro"
        venda.nf_mensagem = f"Falha de comunicação com o emissor: {e}"
    venda.save(update_fields=["nf_status", "nf_chave", "nf_url", "nf_mensagem"])
    return venda


def cancelar_nfce(venda, justificativa):
    if not configurado() or venda.nf_status != "autorizada":
        return venda
    if len(justificativa) < 15:
        raise ErroFiscal("A justificativa precisa ter pelo menos 15 caracteres.")
    r = requests.delete(_url(f"/v2/nfce/{_ref(venda)}"), json={"justificativa": justificativa},
                        auth=(settings.FOCUS_NFE_TOKEN, ""), timeout=40)
    resp = r.json() if r.content else {}
    if resp.get("status") == "cancelado":
        venda.nf_status = "cancelada"
    venda.nf_mensagem = resp.get("mensagem_sefaz") or resp.get("mensagem", "")
    venda.save(update_fields=["nf_status", "nf_mensagem"])
    return venda
