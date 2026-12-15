# Bragança Paulista Agora

Painel de Bragança Paulista em tempo real, com custo zero de hospedagem.

## O que atualiza sozinho

| Seção | Fonte | Frequência |
|---|---|---|
| Tempo agora, próximas 24 h, 7 dias, nascer/pôr do sol | Open-Meteo | ao abrir o site e a cada 10 min |
| Qualidade do ar e índice UV | Open-Meteo (estimativa por modelo) | a cada 10 min |
| Radar de chuva animado | RainViewer | a cada 10 min |
| Nível da represa (Cantareira/Jaguari) + histórico | Sabesp | a cada 30 min (a Sabesp atualiza 1x por dia) |
| Preço dos combustíveis por posto + "compensa etanol?" | ANP | semanal (a ANP publica toda sexta) |
| Alertas de tempestade/chuva forte | INMET | a cada 30 min |
| Focos de queimada num raio de 40 km | INPE (satélite) | a cada 30 min |
| Notícias da cidade **sem política** | Google Notícias + filtro | a cada 30 min |
| Trânsito ao vivo (Fernão Dias e centro) | Waze | em tempo real |
| Feriados, lua, aniversário da cidade | BrasilAPI + cálculo | automático |

A única coisa manual, e opcional, é o arquivo `data/manual.json`, onde ficam a farmácia de plantão (`pharmacy_on_duty`) e a agenda de eventos (`events`).

---

## Como publicar de graça (uns 15 minutos, sem programar)

Você vai precisar de uma conta gratuita no **GitHub** (github.com).

1. **Crie o repositório.** No GitHub, clique em **New repository**. Use o nome `bragancapaulistaagora`, deixe como **Public** (assim o GitHub Actions é ilimitado e grátis) e clique em **Create repository**.
2. **Envie os arquivos.** Na página do repositório, clique em **uploading an existing file** e arraste **todo o conteúdo** desta pasta (inclusive a pasta `.github`). Depois clique em **Commit changes**.
   - A pasta `.github` começa com ponto e pode ficar oculta no seu computador. No Mac, aperte `Cmd + Shift + .` para mostrar arquivos ocultos. No Windows, vá em Explorador → Exibir → Itens ocultos. Se mesmo assim não der para arrastar, crie o arquivo pelo site: **Add file → Create new file**, digite o nome `.github/workflows/collect.yml` e cole o conteúdo.
3. **Ligue o site.** Vá em **Settings → Pages** e, em **Source**, escolha **GitHub Actions**.
4. **Rode a primeira coleta.** Vá em **Actions**, clique em **Collect data and deploy site** e depois em **Run workflow**. Espere uns 2 minutos até ficar verde ✅.
5. O site estará em `https://bragancapaulistaagora.github.io/` (ou `https://SEU-USUARIO.github.io/NOME-DO-REPOSITORIO/`).

A partir daí, tudo roda sozinho a cada 30 minutos, para sempre e sem custo.

### Domínio próprio (necessário para o AdSense)
Crie no repositório um arquivo `CNAME` contendo só o domínio (por exemplo `bragancapaulistaagora.com.br`). Depois aponte o DNS para o GitHub Pages seguindo o guia em Settings → Pages.

### Se algo não aparecer
Na aba **Actions**, abra a última execução e veja o passo **Run collectors**. Cada fonte mostra `[ok]` ou `[error]` com o motivo. Quando uma fonte falha, o site continua mostrando o último dado bom. As fontes públicas às vezes mudam de formato. Se isso acontecer, mande a mensagem de erro e o ajuste costuma ser pequeno.

---

## Como ganhar dinheiro (Google AdSense)

Os anúncios foram pensados para não atrapalhar quem usa o site:
- Há só **2 espaços** de anúncio. O primeiro fica abaixo do tempo, do radar e da represa, ou seja, depois do que as pessoas vêm procurar. O segundo fica no fim da página.
- Os espaços têm o rótulo "Publicidade" e só aparecem depois que você configura o AdSense.
- O site já vem com as páginas **Sobre** e **Política de privacidade**, que o Google exige para aprovar.

### Passo a passo
1. **Registre um domínio próprio** (por exemplo `bragancapaulistaagora.com.br`, cerca de R$ 40 por ano no registro.br). O AdSense **não aprova** endereços `*.github.io`.
   Depois, configure o domínio no GitHub em Settings → Pages → Custom domain.
2. **Troque o e-mail de contato** `contato@exemplo.com` em `sobre.html` e `privacidade.html`.
3. **Deixe o site no ar por umas 2 a 4 semanas** e divulgue antes de pedir aprovação. Com algum tráfego, a chance de aprovação é maior.
4. **Peça a aprovação** em adsense.google.com, informando o seu domínio.
5. **Cole o código de verificação.** O AdSense vai te dar uma linha `<script async src="...adsbygoogle.js?client=ca-pub-...">`. Cole essa linha no `index.html`, no lugar marcado "GOOGLE ADSENSE".
6. **Crie o `ads.txt`.** É um arquivo na raiz do repositório com a linha que o AdSense indicar, algo como `google.com, pub-XXXX, DIRECT, f08c47fec0942fa0`.
7. **Crie os blocos de anúncio.** Depois de aprovado, crie 2 blocos de anúncio **Display** no AdSense e cole os números deles em `ADS_SLOTS` no `index.html`.
8. **Desative os formatos invasivos.** Em **Anúncios → Anúncios automáticos**, deixe desligados os formatos "vinheta" (tela cheia) e "anúncios na página". Assim só aparecem os 2 espaços do site.

## Como fazer o site crescer
- O site é instalável como app: no celular, abra no Chrome e use **Adicionar à tela inicial**.
- Divulgue em grupos de Facebook e WhatsApp de Bragança, principalmente em dia de temporal ou quando a represa e o preço da gasolina viram assunto.
- O botão **Compartilhar** já manda o link pelo WhatsApp.

## Personalizar
- **Filtro de política:** é a lista `POLITICAL_TERMS` em `scripts/collect.py`.
- **Raio das queimadas:** `FIRE_RADIUS_KM` no mesmo arquivo.
- **Cores e textos:** estão em `index.html`.
