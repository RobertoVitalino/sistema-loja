from django.conf import settings

# (url, nome, telas que deixam a aba marcada, só gerente)
MENU = [
    ("painel", "Painel", ["painel"], False),
    ("pdv", "Caixa", ["pdv", "abrir_caixa", "fechar_caixa"], False),
    ("vendas", "Vendas", ["vendas", "venda"], False),
    ("orcamentos", "Orçamentos", ["orcamentos", "orcamento", "orcamento_novo", "orcamento_imprimir"], False),
    ("ordens", "Assistência (OS)", ["ordens", "os", "os_nova", "os_imprimir"], False),
    ("atendimentos", "Serviços externos", ["atendimentos", "atendimento", "atendimento_novo", "atendimento_imprimir"], False),
    ("agenda", "Agenda", ["agenda"], False),
    ("contratos", "Contratos", ["contratos", "contrato", "contrato_novo"], False),
    ("produtos", "Produtos e estoque", ["produtos", "produto", "produto_novo", "entrada_estoque", "ajuste_estoque",
                                        "historico_estoque", "config_precos"], False),
    ("notas", "Entrada por nota", ["notas", "nota", "nota_importar"], False),
    ("clientes", "Clientes", ["clientes", "cliente", "cliente_novo"], False),
    ("fornecedores", "Fornecedores", ["fornecedores", "fornecedor", "fornecedor_novo"], False),
    ("garantia", "Garantia", ["garantia"], False),
    ("financeiro", "Financeiro", ["financeiro", "lancamento", "lancamento_novo"], True),
    ("relatorios", "Relatórios", ["relatorios"], True),
    ("auditoria", "Auditoria", ["auditoria"], True),
]


def loja(request):
    from .seguranca import pode
    user = getattr(request, "user", None)
    menu = [m for m in MENU if user is not None and user.is_authenticated and pode(user, m[0])]
    return {"LOJA_NOME": settings.LOJA_NOME, "LOJA_CNPJ": settings.LOJA_CNPJ,
            "LOJA_ENDERECO": settings.LOJA_ENDERECO, "LOJA_TELEFONE": settings.LOJA_TELEFONE, "LOJA_SLOGAN": settings.LOJA_SLOGAN, "MENU": menu}
