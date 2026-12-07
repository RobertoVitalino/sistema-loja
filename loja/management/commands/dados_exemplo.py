"""Cria produtos, clientes e usuários de exemplo para testar o sistema.

Uso: python manage.py dados_exemplo
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from datetime import timedelta

from django.utils import timezone

from loja.models import Atendimento, Cliente, Contrato, Fornecedor, OrdemServico, Produto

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
    ("7891000000103", "Câmera Bullet Full HD 1080p", "Segurança", 85, 159, 20, 6),
    ("7891000000110", "Câmera Dome Full HD 1080p", "Segurança", 80, 149, 12, 6),
    ("7891000000127", "DVR 8 canais", "Segurança", 380, 649, 4, 2),
    ("7891000000134", "HD 1TB para DVR", "Segurança", 250, 389, 5, 2),
    ("7891000000141", "Fonte 12V 10A colmeia", "Segurança", 45, 89, 8, 3),
    ("7891000000158", "Cabo coaxial + alimentação (metro)", "Segurança", 1.2, 3.5, 500, 100),
    ("7891000000165", "Conector BNC (par)", "Segurança", 1, 3, 200, 50),
    ("7891000000172", "Notebook 15,6\" i5 8GB SSD 256GB", "Computadores", 2400, 3299, 3, 1),
    ("7891000000189", "Impressora multifuncional tanque de tinta", "Impressoras", 780, 1099, 2, 1),
    ("7891000000196", "Nobreak 1200VA", "Energia", 420, 649, 3, 1),
]
SERIE = {"7891000000127", "7891000000172", "7891000000189", "7891000000196"}
SERVICOS = [("SERV-FORMAT", "Formatação com backup", 120, "5933"), ("SERV-CAM", "Mão de obra instalação por câmera", 120, "5933"),
            ("SERV-REDE", "Ponto de rede (cabeamento)", 90, "5933"), ("SERV-VISITA", "Visita técnica", 80, "5933")]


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
                                                                    estoque=est, estoque_minimo=mn,
                                                                    controla_serie=cod in SERIE,
                                                                    garantia_dias=365 if cod in SERIE else 90))
        for cod, nome, preco, cfop in SERVICOS:
            Produto.objects.get_or_create(codigo=cod, defaults=dict(nome=nome, categoria="Serviços", servico=True,
                                                                    preco=preco, cfop=cfop))
        Fornecedor.objects.get_or_create(nome="Distribuidora Exemplo Ltda", defaults={"telefone": "(11) 4000-0000"})
        ana, _ = Cliente.objects.get_or_create(nome="Ana Souza", defaults={"telefone": "(67) 99999-1010"})
        Cliente.objects.get_or_create(nome="Carlos Lima", defaults={"telefone": "(67) 98888-2020"})
        mercado, _ = Cliente.objects.get_or_create(nome="Mercado Bom Preço", defaults={
            "telefone": "(67) 3333-4040", "cpf_cnpj": "12.345.678/0001-90", "endereco": "Av. Exemplo, 1000 - Centro"})
        if not Contrato.objects.exists():
            c = Contrato.objects.create(cliente=mercado, descricao="Suporte a 6 computadores e manutenção das câmeras",
                                        valor_mensal=450, visitas_mes=2)
            Atendimento.objects.create(cliente=mercado, contrato=c, tipo="manutencao", endereco=mercado.endereco,
                                       agendado_para=timezone.now() + timedelta(hours=3),
                                       descricao="Visita mensal: limpeza do DVR e checagem dos PCs do caixa")
            Atendimento.objects.create(cliente=ana, tipo="cameras", endereco="Rua das Flores, 50",
                                       agendado_para=timezone.now() + timedelta(days=1),
                                       descricao="Instalar 4 câmeras bullet e DVR de 8 canais", valor_servico=480)
        if not OrdemServico.objects.exists():
            OrdemServico.objects.create(cliente=ana, equipamento="Notebook", marca_modelo="Dell Inspiron 15",
                                        acessorios="Carregador", defeito="Não liga")
        from django.contrib.auth.models import Group
        User.objects.get(username="vendedor").groups.add(Group.objects.get_or_create(name="Vendedor")[0])
        self.stdout.write(self.style.SUCCESS("Pronto. Usuários: gerente / vendedor, senha troque-esta-senha"))
        self.stdout.write(self.style.WARNING("Só para testes! Em produção crie usuários com senhas fortes."))
