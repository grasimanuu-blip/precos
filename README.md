# Monitor de preços

Site que verifica sozinho, a cada 3 horas, o preço dos produtos que você escolher,
guarda o histórico em gráfico e avisa no **iPhone, no Mac e por e-mail** quando o
preço chega no valor que você quer. Funciona 24h, com o computador desligado, e
é **gratuito** (usa GitHub + ntfy).

```
products.json            ← sua lista de produtos (você edita aqui)
scripts/check_prices.py  ← o robô que busca os preços
.github/workflows/       ← agenda que roda o robô a cada 3h
docs/index.html          ← o painel (site)
docs/data/history.json   ← histórico de preços (atualizado sozinho)
```

## 1. Colocar no ar (uma vez só)

1. Crie uma conta grátis em <https://github.com>.
2. Crie um repositório novo (**New repository**), por exemplo `precos`, marcado
   como **Public** (o site grátis exige repositório público; a lista de produtos
   fica visível para quem tiver o link).
3. Envie todos os arquivos desta pasta para o repositório
   (**Add file → Upload files**). A pasta `.github` fica oculta no Finder: aperte
   `Cmd + Shift + .` para mostrá-la e arraste-a junto.
4. Ative o site: **Settings → Pages → Branch: `main` / pasta `/docs` → Save**.
   Em 1 ou 2 minutos o painel abre em `https://SEU-USUARIO.github.io/precos/`.
5. Libere o robô para salvar o histórico: **Settings → Actions → General →
   Workflow permissions → Read and write permissions → Save**.

## 2. Receber alertas (iPhone, Mac e e-mail)

Os avisos usam o **ntfy**, um app gratuito de notificações.

1. Instale o app **ntfy** no iPhone (App Store). No Mac, instale o mesmo app pela
   App Store (Macs com chip Apple) ou abra <https://ntfy.sh/app> no navegador e
   permita notificações.
2. Nos dois, toque em **+** e assine um tópico com um nome difícil de adivinhar,
   por exemplo `precos-ana-7k2q9x` (quem souber o nome pode ler os avisos).
3. No GitHub: **Settings → Secrets and variables → Actions → New repository secret**:
   `NTFY_TOPIC` = o nome do tópico (ex.: `precos-ana-7k2q9x`).

**Cópia por e-mail (opcional).** Os e-mails saem de uma conta Gmail sua:

1. Ative a verificação em duas etapas da conta Google e crie uma **senha de app**
   em <https://myaccount.google.com/apppasswords> (nome: "Monitor de preços").
2. Crie mais três secrets no GitHub:
   - `GMAIL_USER` = o Gmail que vai enviar (ex.: `voce@gmail.com`)
   - `GMAIL_APP_PASSWORD` = a senha de app de 16 letras
   - `ALERT_EMAIL` = o e-mail que recebe os alertas (pode ser Hotmail, Outlook etc.)

Você recebe um aviso quando o preço fica **igual ou abaixo do alvo**, e outro se
ele cair ainda mais. Se voltar a subir acima do alvo, o alerta é rearmado.

## 3. Adicionar ou tirar produtos

No painel, clique em **+ Produto** (abre o `products.json` para edição no GitHub).
Cada produto é um bloco assim:

```json
{
  "id": "ssd-kingston",
  "name": "SSD Kingston NV2 1TB",
  "url": "https://www.kabum.com.br/produto/...",
  "target_price": 350.00
}
```

- `id`: um apelido único, sem espaços.
- `target_price` (opcional): o preço que dispara o alerta. Sem ele, você é avisada toda vez que o preço cair.
- `name` (opcional): para Mercado Livre, o nome é preenchido sozinho.
- `selector` (opcional): se o robô não achar o preço, informe o seletor CSS do
  elemento que mostra o preço na página.

Separe os blocos com vírgula. Ao salvar (**Commit changes**), o robô roda na hora.
Para forçar uma verificação, use **Verificar agora → Run workflow**.

## Quais lojas funcionam

O robô lê o preço que a própria loja publica na página para o Google
(dados estruturados). Testado em 29/11/2026:

| Loja | Funciona? |
|---|---|
| Kabum | Sim |
| Mercado Livre | Sim, pela API oficial (precisa de `ML_CLIENT_ID` e `ML_CLIENT_SECRET`) |
| Amazon | Não: exige verificação anti-robô |
| Magazine Luiza | Não: bloqueia acesso automático (erro 403) |

Muitas outras lojas (Shopify, VTEX, Nuvemshop, lojas de marcas) publicam o preço
do mesmo jeito e costumam funcionar. Quando um produto falha, o painel mostra o
motivo no cartão.

## Rodar no seu computador (opcional, para testar)

```bash
pip3 install -r requirements.txt
python3 scripts/check_prices.py
```
