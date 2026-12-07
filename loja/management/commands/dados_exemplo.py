"""Cria produtos, clientes e usuários de exemplo para testar o sistema.

Uso: python manage.py dados_exemplo
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from loja.models import Cliente, OrdemServico, Produto

PRODUTOS = [
    ("7891000000011", "Mouse óptico USB", "Periféricos", 12, 29.9, 24, 5),
    ("7891000000028", "Teclado ABNT2 USB", "Periféricos", 28, 59.9, 15, 5),
    ("7891000000035", "SSD 480GB SATA", "Armazenamento", 135, 229, 8, 3),
    ("7891000000042", "Memória DDR4 8GB", "Hardware", 95, 169, 2, 4),
    ("7891000000059", "Pendrive 64GB", "Armazenamento", 22, 49.9, 30, 10),
    ("7891000000066", "Cabo HDMI 2m", "Cabos", 9, 24.9, 40, 10),
    ("7891000000073", "Fonte 500W 80 Plus", "Hardware", 210, 349, 4, 2),
    ("7891000000080", "Headset gamer P2", "Periféricos", 60, 119, 6, 3),
    ("7891000000097", "Roteador Wi-Fi AC1200", "Rede", 150, 259, 1, 2),
]


class Command(BaseCommand):
    help = "Cria dados de exemplo"

    def handle(self, *args, **kw):
        User = get_user_model()
        if not User.objects.filter(username="gerente").exists():
            User.objects.create_user("gerente", password="troque-esta-senha", first_name="Gerente", is_staff=True,
                                     is_superuser=True)
        if not User.objects.filter(username="vendedor").exists():
            User.objects.create_user("vendedor", password="troque-esta-senha", first_name="Vendedor")
        for cod, nome, cat, custo, preco, est, mn in PRODUTOS:
            Produto.objects.get_or_create(codigo=cod, defaults=dict(nome=nome, categoria=cat, custo=custo, preco=preco,
                                                                    estoque=est, estoque_minimo=mn))
        Produto.objects.get_or_create(codigo="SERV-FORMAT", defaults=dict(nome="Formatação com backup", categoria="Serviços",
                                                                          servico=True, preco=120, cfop="5933"))
        ana, _ = Cliente.objects.get_or_create(nome="Ana Souza", defaults={"telefone": "(67) 99999-1010"})
        Cliente.objects.get_or_create(nome="Carlos Lima", defaults={"telefone": "(67) 98888-2020"})
        if not OrdemServico.objects.exists():
            OrdemServico.objects.create(cliente=ana, equipamento="Notebook", marca_modelo="Dell Inspiron 15",
                                        acessorios="Carregador", defeito="Não liga")
        self.stdout.write(self.style.SUCCESS("Pronto. Usuários: gerente / vendedor, senha troque-esta-senha"))
