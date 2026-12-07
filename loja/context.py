from django.conf import settings


def loja(request):
    return {"LOJA_NOME": settings.LOJA_NOME, "LOJA_CNPJ": settings.LOJA_CNPJ,
            "LOJA_ENDERECO": settings.LOJA_ENDERECO, "LOJA_TELEFONE": settings.LOJA_TELEFONE}
