# Sistema Vitalino Tech

Sistema web completo para loja de informática e serviços: caixa (PDV), produtos e estoque,
orçamentos, assistência técnica (OS de bancada), serviços externos como instalação de câmeras,
redes e manutenção, agenda dos técnicos, contratos de manutenção mensal, fornecedores,
financeiro, consulta de garantia, relatórios e emissão de NFC-e. Feito em Python/Django com PostgreSQL,
para rodar na nuvem e ser usado por vários computadores ao mesmo tempo, cada funcionário
com seu login.

## O que o sistema faz

- **Caixa:** abertura com troco inicial, venda por código de barras ou busca, dinheiro com troco,
  Pix, débito e crédito parcelado, desconto, CPF na nota, recibo para impressão e fechamento
  de caixa com conferência do dinheiro na gaveta. Cada funcionário tem o seu caixa.
- **Estoque:** baixa automática na venda, entrada de mercadoria, inventário (ajuste), alerta de
  estoque mínimo e histórico de cada movimento com quem fez.
- **Ordens de serviço:** cadastro do equipamento, acessórios, senha, defeito, diagnóstico, técnico,
  valores de mão de obra e peças, previsão de entrega, status (aberta → aguardando aprovação →
  aprovada → em reparo → pronta → entregue) e comprovante em duas vias para assinatura.
- **Entrada por nota fiscal:** importa o XML da NF-e do fornecedor ou baixa a nota pela chave de 44
  dígitos do DANFE (Focus NFe com o certificado A1). Reconhece os produtos pelo EAN ou pelo código do
  fornecedor (aprende o vínculo e as unidades por embalagem), cadastra os novos, calcula o custo real
  com frete, IPI, ST e despesas rateados, sugere o preço pela margem (geral e por categoria, com aviso
  de margem mínima), dá entrada no estoque, cadastra o fornecedor e lança as duplicatas em contas a pagar.
- **Peças na OS:** as peças usadas saem do estoque e somam no valor da OS.
- **Orçamentos:** itens do estoque ou avulsos (mão de obra, encomenda), impressão para o cliente
  aprovar e conversão com um clique em venda no caixa, serviço externo ou OS de bancada.
- **Serviços externos:** instalação de câmeras/CFTV, rede e cabeamento, alarme, manutenção no local.
  Agenda semanal por técnico, endereço, materiais usados com baixa no estoque e número de série,
  ordem de serviço impressa para o cliente assinar no local.
- **Contratos de manutenção:** valor mensal, visitas incluídas, controle de visitas feitas no mês e
  geração automática das mensalidades em contas a receber.
- **Garantia:** número de série e data de garantia gravados em cada item vendido ou instalado;
  consulta por série, cliente, CPF ou número da venda.
- **Financeiro** (só gerente): contas a pagar e a receber, atrasos e saldo do mês. OS entregues e
  serviços concluídos entram sozinhos como "a receber".
- **Fornecedores:** cadastro e vínculo com os produtos.
- **Clientes:** cadastro com histórico de compras e de ordens de serviço.
- **Relatórios** (só gerente): faturamento, lucro bruto, vendas por forma de pagamento,
  mais vendidos, vendas por vendedor, serviços entregues e valor parado em estoque.
- **Nota fiscal:** NFC-e pela API da [Focus NFe](https://focusnfe.com.br). Sem o token configurado,
  as vendas funcionam normalmente e ficam com a nota "Não emitida".
- **Administração** (`/admin`): usuários e permissões, e cadastro avançado.

Usuários com "Membro da equipe" (is_staff) são gerentes: veem relatórios e podem cancelar vendas.

## Rodar no computador (para testar)

```bash
python -m venv .venv && source .venv/bin/activate   # no Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py dados_exemplo      # cria produtos de exemplo e os usuários gerente/vendedor
python manage.py runserver
```

Abra http://127.0.0.1:8000 e entre com `gerente` / `troque-esta-senha`.

Testes: `python manage.py test loja`

## Publicar na nuvem (Render)

1. Crie uma conta em https://render.com e conecte o GitHub.
2. Clique em **New > Blueprint** e escolha este repositório. O arquivo `render.yaml` cria o site e o
   banco PostgreSQL.
3. Nome, CNPJ, endereço e telefone da Vitalino Tech já vêm preenchidos (dá para mudar nas variáveis de ambiente).
4. Depois de publicado, abra o **Shell** do serviço e rode `python manage.py createsuperuser`
   para criar o seu usuário de gerente. Os funcionários são criados em `/admin`.

## Ligar a nota fiscal (NFC-e)

1. Ter o CNPJ com inscrição estadual em MS e o **certificado digital A1**.
2. Pedir à Sefaz-MS o credenciamento para NFC-e e o **CSC** (o contador costuma fazer isso).
3. Contratar a Focus NFe, cadastrar a empresa, enviar o certificado e o CSC.
4. Com o contador, preencher o **NCM** de cada produto e confirmar o CFOP e a situação tributária
   (o padrão no código é CSOSN 102, Simples Nacional, em `loja/fiscal.py`).
5. Colocar o token em `FOCUS_NFE_TOKEN`, testar com `FOCUS_NFE_AMBIENTE=homologacao` e só depois
   mudar para `producao`.

Limites atuais: NFC-e é só para pessoa física. Venda para empresa (CNPJ) precisa de NF-e modelo 55,
e serviços da assistência precisam de NFS-e da prefeitura de Alcinópolis. As duas ficam para
a próxima etapa.
