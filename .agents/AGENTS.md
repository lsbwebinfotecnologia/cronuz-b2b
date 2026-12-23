# Regras de Desenvolvimento e Arquitetura - Cronuz B2B

Este documento estabelece diretrizes críticas de segurança, banco de dados, deploy e organização de arquivos para qualquer agente ou desenvolvedor atuando neste repositório.

---

## 🖥️ 0. Infraestrutura de Produção

> [!IMPORTANT]
> **SEMPRE use este servidor quando o usuário pedir para subir para produção ou fazer deploy.**
> Nunca assuma outro IP ou servidor sem confirmação explícita do usuário.

### Servidor de Produção (DigitalOcean)
| Item | Valor |
|---|---|
| **IP** | `64.23.182.183` |
| **Usuário SSH** | `root` |
| **Acesso** | `ssh root@64.23.182.183` |
| **Diretório do projeto** | `/var/www/cronuz` |
| **Frontend** | PM2 — processo `cronuz-frontend` — porta `3000` |
| **Backend** | systemd — serviço `cronuz-backend` — porta `8000` |

### Banco de Dados PostgreSQL (Produção)
| Item | Valor |
|---|---|
| **Host** | `localhost` (no próprio servidor) |
| **Banco** | `cronuz_b2b` |
| **Usuário** | `cronuz_admin` |
| **Senha** | `cronuz_password_123` |
| **Conexão psql** | `PGPASSWORD=cronuz_password_123 psql -U cronuz_admin -h localhost -d cronuz_b2b` |

### Comandos Padrão de Deploy
```bash
# Pull + Build Frontend + Restart
cd /var/www/cronuz && git pull origin main
cd /var/www/cronuz/frontend && npm run build
pm2 restart cronuz-frontend

# Restart Backend
systemctl restart cronuz-backend

# Validação final
curl -s -o /dev/null -w 'Backend: %{http_code}\n' http://localhost:8000/dashboard/metrics -H 'Authorization: Bearer test'
curl -s -o /dev/null -w 'Frontend: %{http_code}\n' http://localhost:3000
```

---

## 📁 1. Organização de Arquivos e Pastas

Para manter a raiz do projeto limpa e organizada, aplicam-se as seguintes regras de diretórios:

### 🧪 Arquivos de Teste e Validação:
* **NÃO crie arquivos de teste, scripts temporários ou patches diretamente na raiz do projeto.**
* Todos os arquivos de teste, scripts de validação e patches de ajuste (ex: `test_*.py`, `patch_*.py`, `fix_*.py`) devem obrigatoriamente ser colocados dentro da pasta `tests/` localizada na raiz do projeto.

### 🚀 Controle de Deploy:
* Todos os arquivos que controlam ou guiam deploys em produção (como roteiros de deploy `DEPLOY_*.md` ou scripts SQL de alteração de banco de dados `.sql`) devem ser criados dentro da pasta `deploy/` na raiz do projeto.
* Assim que um deploy for **finalizado e executado com sucesso**, todos os arquivos e instruções correspondentes àquele deploy devem ser movidos para a pasta **`deploy/processed/`**.

### 📦 Pasta de Uploads e Arquivos Dinâmicos (`uploads/`):
* A pasta `uploads/` localizada na raiz do projeto armazena imagens, capas, boletos e notas fiscais dinamicamente. **Ela NUNCA deve ser removida do servidor de produção**, pois contém arquivos ativos de cada seller/cliente.
* **Manter o `.gitignore` Intacto**: Essa pasta já está devidamente configurada no `.gitignore`. **NUNCA altere ou remova as regras de ignore já existentes no `.gitignore`**. Toda nova feature ou módulo deve obrigatoriamente armazenar seus arquivos dinâmicos dentro das estruturas já ignoradas pelo Git.
* **Estrutura e Isolamento Obrigatório por Seller**:
  - Cada seller/empresa deve ter **sua própria pasta e estrutura isolada** de arquivos: `uploads/<company_id>/...` (ex: `uploads/<company_id>/products/`, `uploads/<company_id>/sheets/`, `uploads/<company_id>/invoices/`).
  - **NUNCA grave arquivos soltos na raiz de `uploads/`**.
  - O backend deve sempre verificar e criar a subpasta do seller dinamicamente antes de gravar o arquivo (ex: `Path.mkdir(parents=True, exist_ok=True)`).

### 🛡️ Regra Mandatória: Limite de Tamanho de Arquivos (Proteção do Software):
> [!IMPORTANT]
> **Todo e qualquer upload de arquivos realizado por sellers (planilhas de produtos/estoque, fotos/capas, PDFs, notas fiscais, boletos, etc.) DEVE OBRIGATORIAMENTE possuir limite rígido de tamanho de arquivo.**
> Essa diretriz é vital para **preservar a vida útil do software**, a estabilidade dos workers (evitando estouro de memória RAM / OOM Killer do Uvicorn/Gunicorn) e o espaço em disco do servidor de produção.

#### Diretrizes de Limites de Tamanho por Tipo:
1. **Imagens e Capas de Produtos (`JPG`, `PNG`, `WEBP`)**:
   - Limite máximo permitido: **5 MB** por arquivo.
   - Sempre que possível, aplicar compressão no backend antes de persistir em disco.
2. **Planilhas de Importação (`XLSX`, `CSV`, `ODS`)**:
   - Limite máximo permitido: **10 MB** por arquivo.
   - O processamento deve ser streaming/chunked para não carregar planilhas gigantescas inteiras na memória RAM de uma só vez.
3. **Documentos e Fiscais (`PDF`, `XML`, `TXT`)**:
   - Limite máximo permitido: **10 MB** por arquivo.
4. **Teto Máximo Absoluto do Sistema**:
   - Nenhum endpoint de upload deve permitir arquivos superiores a **15 MB**.
5. **Validação em Duas Camadas**:
   - **No Frontend**: Validar `file.size` no cliente antes do envio, bloqueando e alertando o usuário imediatamente com mensagem amigável caso o arquivo ultrapasse o limite.
   - **No Backend**: O endpoint deve obrigatoriamente checar o tamanho do stream/payload antes de salvar em disco. Se exceder, abortar imediatamente retornando `HTTP 413 (Payload Too Large)` ou `HTTP 400`: *"O arquivo excede o limite máximo permitido de X MB para este tipo de envio."*.

---

## 🔒 2. Segurança e Armazenamento de Credenciais/Certificados

> [!IMPORTANT]
> **NUNCA armazene certificados, chaves privadas, tokens ou arquivos de credenciais diretamente na estrutura de pastas físicas do projeto (como a pasta `certs/`).**

### Diretriz:
1. **Armazenamento em Banco de Dados**: Todos os certificados e chaves (como os do Banco Inter MTLS) devem ser armazenados exclusivamente no banco de dados (ex: colunas `inter_cert_content` e `inter_key_content` da tabela `cmp_settings`).
2. **Arquivos Temporários (Stateless)**: Se uma biblioteca ou API exigir um caminho de arquivo físico para autenticação (como o MTLS do Banco Inter), o backend deve:
   * Criar um arquivo temporário em disco no diretório temporário do sistema operacional (usando a biblioteca `tempfile` do Python).
   * Escrever o conteúdo do banco de dados no arquivo temporário.
   * Utilizar o arquivo na requisição.
   * **Destruir/apagar** o arquivo temporário imediatamente após o encerramento do ciclo da requisição (ex: usando blocos `try/finally` ou destrutores de classe `__del__`).
3. **Certificados NFS-e (`.pfx`) — Arquivos Persistentes em Disco**:
   * Os certificados digitais para emissão de NFS-e ficam salvos **fisicamente em disco** no servidor de produção, sob o caminho:
     * `certs/nfse/<company_id>/<nome_do_arquivo>.pfx`
   * Esses arquivos são exclusivos de cada cliente (seller) e **NUNCA devem ser removidos** por processos de deploy, limpeza de Git (`git clean -fd`) ou qualquer outra operação automática.
   * A pasta `certs/` e suas subpastas estão no `.gitignore` justamente para proteção, mas isso também significa que o Git **não as rastreia** — portanto, backups manuais ou via scripts de deploy devem ser previstos.
   * Se um certificado `.pfx` for perdido (ex: após uma limpeza indevida), o sistema retornará erro `REJECTED: Certificado não encontrado em: /var/www/cronuz/certs/nfse/<id>/...`. Nesse caso, o usuário deverá re-enviar o certificado via painel de configurações.
4. **Controle do Git**: Garanta que a pasta `certs/` e quaisquer extensões de certificados (como `.crt`, `.key`, `.pem`, `.pfx`, `.p12`) estejam permanentemente configuradas no `.gitignore`.

---

## 🗄️ 3. Regras de Banco de Dados (PostgreSQL)

> [!CAUTION]
> **NÃO execute comandos de UPDATE ou DELETE no banco de dados de produção sem autorização prévia explícita do usuário.**

* **Banco Local e Produção**: O banco de dados do projeto é PostgreSQL. **NÃO utilize SQLite** em hipótese alguma.
* **Mapeamento de Banco (Migrations)**: Sempre que realizar alterações de estrutura no banco de dados (DDL), crie um arquivo de deploy detalhado na pasta `deploy/` com os comandos SQL exatos necessários para o deploy em produção.
* **Foreign Keys**: Ao criar relacionamentos no SQLAlchemy, garanta explicitamente a ausência de chaves estrangeiras ambíguas, especificando sempre `foreign_keys` nos relacionamentos para referências duplas.

---

## ⚙️ 4. Regras de Deploy e Execução de Processos

* **Deploy Seguro**: Nunca faça `git push`, deploy ou modificações diretas no servidor de produção a menos que explicitamente autorizado no prompt atual (ex: *"sobe pra producao"*). Se o usuário disser *"apenas no local"*, restrinja-se a simulações e execuções no ambiente local.
* **Integridade do Worker**: Antes de finalizar qualquer tarefa relacionada ao backend, verifique se o worker do Uvicorn/Gunicorn no servidor de produção não ficou travado em estado Zumbi.
* **Validação de API**: Após qualquer alteração que afete o backend, valide se a API subiu corretamente respondendo com status HTTP 200 OK na porta `8000` via teste local (ex: `curl`).

---

## 🌿 5. Estratégia de Git Branching

### Branch `main` — Produção
* A branch `main` é a branch de **produção/código estável**.
* Ela é a única implantada no servidor de produção (DigitalOcean).
* **Nunca desenvolva diretamente na `main`.** Todo código novo deve passar por uma feature branch antes de ser mesclado.

### Criando uma Feature Branch (Windows ou Mac)
Antes de iniciar qualquer funcionalidade ou correção, crie uma branch isolada a partir da `main` atualizada:

```bash
git checkout main
git pull origin main
git checkout -b feature/nome-da-funcionalidade
```

* Tudo o que for desenvolvido ficará isolado nessa branch até estar testado e aprovado.
* Use nomes descritivos para as branches (ex: `feature/busca-por-cpf`, `fix/trava-valor-os`, `feat/dia-vencimento-recorrente`).

### Publicando para Produção
Somente quando a funcionalidade estiver **testada e aprovada**, faça o merge da feature branch para a `main`:

```bash
git checkout main
git pull origin main
git merge feature/nome-da-funcionalidade
git push origin main
```

* Após o merge, a `main` é implantada no servidor de produção mediante autorização explícita do usuário (ex: *"sobe pra producao"*).
* Feature branches concluídas podem ser deletadas após o merge:

```bash
git branch -d feature/nome-da-funcionalidade
git push origin --delete feature/nome-da-funcionalidade
```

> [!IMPORTANT]
> Esta regra se aplica tanto ao desenvolvimento no **Windows** quanto no **Mac**. Nenhum agente ou desenvolvedor deve fazer commits diretos na `main` sem passar pelo fluxo de feature branch.

---

## 📱 6. Padrão de UI e Responsividade — Mobile First

> [!IMPORTANT]
> **Todo e qualquer desenvolvimento de interface (UI/UX) daqui em diante DEVE obrigatoriamente seguir o modelo Mobile First.**
> Esta regra se aplica a **todo o projeto**: Painel Administrativo (Seller e Master), Storefront (Loja B2B) e Portais Públicos.

### Diretrizes Obrigatórias para Novas Telas e Componentes:
1. **Abordagem Mobile First**: Qualquer tela, modal, tabela, formulário ou componente criado ou modificado deve ser desenhado e testado primeiramente pensando na usabilidade em telas móveis (smartphones e tablets).
2. **Preservação da Experiência Desktop**: O código responsivo deve utilizar classes condicionais do Tailwind CSS (ex: `hidden md:flex`, `grid-cols-1 sm:grid-cols-2 lg:grid-cols-4`, `p-3 md:p-6`), garantindo que a visão em monitores e laptops permaneça limpa, espaçosa e inalterada.
3. **Navegação e Touch Targets**:
   - Menus laterais em mobile devem utilizar gaveta deslizante (`Mobile Drawer`) ou abas roláveis horizontais.
   - Botões, campos de entrada e áreas clicáveis devem ter dimensões adequadas para toque em telas de celular.
4. **Tabelas e Listagens**:
   - Todas as tabelas de dados no dashboard ou loja devem ser contidas em elementos com `overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800` para evitar estouros de tela em celulares.
5. **Padrão Oficial de Escala Tipográfica e Legibilidade (Sem Fontes Micro)**:
   - **Proibição de Fontes Micro (`text-[9px]` / `text-[10px]`) em Dados e Menus**: Nunca utilize `text-[9px]` ou `text-[10px]` para células de tabelas, inputs, filtros, botões ou abas de navegação. O texto deve ser imediatamente legível em monitores desktop e notebooks sem forçar a vista, mantendo elegância e alta densidade sem exagero:
     - **Cabeçalhos de Tabelas (`<thead>`), Rótulos de Campo (`label`) e Badges**: Utilizar **`text-xs` (`12px`)** com `font-semibold` ou `font-bold`.
     - **Corpo de Tabelas/Grades (`<tbody>`), Botões, Abas de Navegação, Filtros e Inputs**: Utilizar **`text-[13px]` (`13px`)** ou **`text-sm` (`14px`)** como padrão oficial.
     - **Títulos de Seções / Cards**: Utilizar `text-sm` (`14px`) a `text-base` (`16px`) com `font-bold`.

---

## 💰 7. Padrão Obrigatório de Máscara Automática para Valores e Moedas (Frontend)

> [!IMPORTANT]
> **Todo e qualquer campo de entrada (input) que envolva valores financeiros (R$, preço unitário, custo, frete, subtotal, total) ou percentuais (desconto %, comissão %, etc.) DEVE OBRIGATORIAMENTE possuir máscara automática em tempo real no padrão brasileiro (BRL / pt-BR).**
> Esta diretriz é mandatória para todo novo módulo, tela, modal ou componente criado no Cronuz B2B.

### Diretrizes Mandatórias:
1. **PROIBIDO o uso de `<input type="number">` cru para valores financeiros e percentuais**:
   - Inputs numéricos crus geram problemas com separadores decimais (vírgula vs ponto), setas (`spinners`) indesejadas na interface, falhas de precisão e péssima experiência de digitação móvel.
2. **Componente Padrão Oficial (`CurrencyInput`)**:
   - Todo campo financeiro ou percentual deve utilizar o componente padronizado [`CurrencyInput`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/frontend/src/components/CurrencyInput.tsx) (`@/components/CurrencyInput`).
3. **Valores Monetários em Reais (R$)**:
   - Configurar sempre com prefixo monetário: `prefixStr="R$ "` (ex: `R$ 1.250,50`).
   - Digitação contínua estilo ATM (onde cada dígito entra como centavo).
4. **Percentuais de Desconto ou Margem (%)**:
   - Configurar sempre com sufixo percentual: `suffixStr="%"` e trava de limite `max={100}` (ex: `10,00%`).
5. **Alternância entre R$ e % em Descontos**:
   - Em locais onde for permitido conceder desconto tanto em valor nominal (R$) quanto em percentual (%), deve-se disponibilizar um alternador visual simples (`R$` / `%`), aplicando a máscara correspondente de acordo com o modo ativo.

---

## 🏛️ 8. Arquitetura Funcional: Horus Direct DBM (Isolamento, UI Moderna & Experiência Excel) vs. Rotinas Padronizadas do Cronuz

> [!IMPORTANT]
> **Isolamento Arquitetural, Visual Moderno e Ergonomia de Planilha Excel do Ecossistema Horus Direct DBM**:
> 1. **Independência Total das Rotinas Padronizadas do Cronuz B2B**:
>    - Todas as tratativas de telas (`/dbm/*`, `/proposals/desk`), rotinas de backend (`ebook_pearson.py`, `horus_sql.py`, `dbm.py`), sincronizações e dinâmicas operacionais do **Horus Direct DBM** **fogem e NÃO possuem vínculos diretos** com as rotinas padronizadas do Cronuz B2B (como o cadastro padrão de produtos `/products`, Storefront B2B, PDV ou Mesa Comercial padrão).
>    - Campos, regras de negócio (como múltiplos ISBNs de e-book, controle de tiragens, royalties, contratos autorais, código DBM, repasse Pearson/Bookwire, janela de novidades `-9m a +6m`) e comportamentos do DBM devem ser tratados em suas próprias telas e fluxos dedicados, sem descaracterizar nem depender das telas padrão do Cronuz.
> 2. **Padrão Visual & Operacional Mandatório: UI Moderna e Limpa + Experiência Nativa de Planilha Excel**:
>    - **Estética Moderna, Limpa e Suave (Sem Clones Datados dos Anos 90)**:
>      - As telas do DBM não devem copiar cores pesadas ou bordas chanfradas antigas do Microsoft Access anos 90. Devem utilizar um design **SaaS moderno, limpo e confortável para uso prolongado** (tons suaves `slate-50`/`white`, acentos discretos em `indigo`/`slate`, tipografia nítida e organização modular em cartões/seções claras).
>    - **Proibição de Redundâncias Operacionais e Repetição de Botões**:
>      - **NUNCA duplique botões de mesma função na mesma tela/rotina** (ex.: colocar `+ Novo Orçamento` na barra de topo e repetir outro botão `+ Novo` no cabeçalho do card de filtros ou dentro do estado vazio da tabela, ou repetir botões de ação em todas as linhas quando já existe a ação principal no topo).
>      - Cada ação primária (como `Novo Orçamento`, `Nova Empresa`, `Novo Produto`) deve existir em **um único ponto claro no topo da tela**, mantendo a interface enxuta, intuitiva e livre de poluição visual.
>    - **Experiência 100% Excel / Planilha de Alta Produtividade**:
>      - **Navegação Fluida por Teclado**: Uso intensivo de setas (`↑`, `↓`, `←`, `→`), `Home`, `End`, `Enter` (para avançar campo ou abrir ficha), `Tab`, `Duplo Clique`, `F2` (atalho de salvamento rápido) e `Esc` (retorno instantâneo à planilha).
>      - **Grades de Alta Densidade (`Spreadsheet View`)**: Colunas alinhadas com fontes monoespaçadas para ISBNs, códigos Horus, saldos e preços, tipografia confortável e legível (**cabeçalhos e badges em `text-xs` / `12px` e células de dados, filtros e botões em `text-[13px]` / `13px` ou `text-sm` / `14px`**, sem fontes micro de `10px`), edição inline rápida na grade ou em sub-planilhas (como a planilha de **Tiragens & Custos**), filtros instantâneos e barra inferior de navegação rápida de registros (`|< < Registro X de N > >|`).
>      - **Enriquecimento Híbrido Horus (API REST + SQL Direct)**: Aproveitar ao máximo os metadados ricos já disponíveis no Horus (Preço de Capa, Saldo Disponível, Saldo Consignado, Giro, Autor, Editora, Gênero/Assunto, Unidades por Caixa, Peso, Dimensões e Data de Lançamento) evitando campos redundantes ou nomenclaturas legadas confusas.
> 3. **Isolamento Exclusivo do DBM da EO Editora (Olhares) vs. Módulo `Análise de Itens` (`/horus-direct/analise-itens`)**:
>    - As telas originais do DBM (`/dbm/products`, `/dbm/companies`, `/dbm/proposals` e `/proposals/desk`) são de **uso dedicado e exclusivo da EO Editora (Olhares)** em produção e **NUNCA devem ser descaracterizadas ou modificadas** por demandas multi-filial de outros sellers.
>    - Para os demais sellers que operam com Horus SQL Direct e múltiplas filiais/locais (`Filiais do Seller` em `/logistics/branches`), existe o módulo dedicado **`Análise de Itens` (`/horus-direct/analise-itens`)** dentro do menu **Horus Direct** (controlado pela flag `horus_sql_feature_analise_itens`), que suporta sincronização segura em segundo plano para grandes acervos, filtro por Empresa/Filial/Local configurado, Consignado Enviado e Consignado Recebido (`TABELA_SALDO_ITENS_GERAL`), Custo Médio por Filial, Última Entrada de Compra e Consignação sem Ajustes (`NF_ENTRADA` + `TABELA_MOVIMENTACAO`) e exportação de relatório multi-filial para reposição.
> 4. **Nomenclatura Oficial e Isolamento Estrito: `DBM Order (Olhares)` vs. `B2B Order Desk (Order Padrão B2B)`**:
>    - Para evitar qualquer interferência entre as rotinas de pedidos desenvolvidas para a **EO Editora (Olhares)** e as rotinas padronizadas do **Cronuz B2B**, adota-se a seguinte nomenclatura oficial de arquitetura:
>      1. **`DBM Order (Olhares)`** (também referenciado como *Pedido DBM*, *Mesa DBM Olhares* ou *Orçamentos DBM*):
>         - **Público-Alvo**: Exclusivo da **EO Editora (Olhares)**.
>         - **Rotas de Frontend**: [`/proposals/desk`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/frontend/src/app/%28dashboard%29/proposals/desk/page.tsx) e [`/dbm/proposals`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/frontend/src/app/%28dashboard%29/dbm/proposals/page.tsx).
>         - **Backend**: [`backend/app/api/dbm.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/api/dbm.py) e [`backend/app/api/horus_sql.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/api/horus_sql.py).
>         - **Regra de Isolamento**: Qualquer melhoria ou regra solicitada para o **`DBM Order (Olhares)`** deve ser implementada **estritamente** em `/proposals/desk` e `dbm.py`, sem alterar a mesa padrão do B2B.
>      2. **`B2B Order Desk (Order Padrão B2B)`** (também referenciado como *Mesa de Pedidos B2B*, *Order Padrão* ou *Intake B2B*):
>         - **Público-Alvo**: Módulo padrão do SaaS Cronuz B2B (`module_order_intake`), ativável via painel Master (`/companies/[id]/modules`) para qualquer Seller B2B.
>         - **Rotas de Frontend**: [`/orders/intake`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/frontend/src/app/%28dashboard%29/orders/intake/page.tsx) (Listagem e KPIs da Mesa) e [`/orders/intake/[id]`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/frontend/src/app/%28dashboard%29/orders/intake/%5Bid%5D/page.tsx) (Tela de Digitação, Seleção de Cliente, Importação e Validação — incluindo `/orders/intake/new`).
>         - **Backend**: [`backend/app/api/order_intake.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/api/order_intake.py) e [`backend/app/api/orders.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/api/orders.py) (`origin = "intake_desk"`).
>         - **Identidade Visual & Isolamento de Código**: A tela de digitação/validação do **`B2B Order Desk`** (`/orders/intake/[id]`) adota a mesma **estética e ergonomia de planilha de alta produtividade** do DBM Order (barra de comando superior com seleção de cliente, cards retráteis de contexto do cliente, gaveta retrátil de importação Excel/PDF/Texto, barra de digitação rápida por teclado e grade estilo Excel com colunas redimensionáveis), mas possui **código-fonte, endpoints e políticas comerciais (`cmp_settings`) 100% independentes**. Qualquer funcionalidade solicitada para o **`B2B Order Desk (Order Padrão)`** deve ser aplicada exclusivamente em `/orders/intake/*` e `order_intake.py`, sem jamais interferir nas rotinas do **`DBM Order (Olhares)`**.

---

## 📦 9. Arquitetura de Consulta Horus ERP (`SD_*` vs `AC_*` e Pesquisa Storefront)

> [!IMPORTANT]
> **NUNCA remova ou confunda os parâmetros `SD_*` e `AC_*` nas consultas `Busca_AcervoB2B` do Horus ERP.**
> Alterações indevidas nesses parâmetros quebram o cálculo de saldo por local ou fazem aparecer livros zerados/de outras editoras em bancos Horus compartilhados (ex: Editora Compor / Grupo LE).

### Regras Arquiteturais Mandatórias:
1. **Parâmetros `SD_*` (`SD_COD_EMPRESA`, `SD_COD_FILIAL`, `SD_LOCAL_ESTOQUE` — Cálculo de Saldo Disponível)**:
   - Determinam de qual empresa, filial e local de estoque o Horus deve calcular o campo `SALDO_DISPONIVEL`.
   - **DEVEM sempre ser enviados** em [`busca_acervo_b2b`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/integrators/horus_products.py) quando configurados em `cmp_settings`, pois todos os módulos (Storefront, Dropship, Intake, Bookinfo Hub, PDV) dependem do saldo real do local configurado.
   - Os parâmetros `SD_*` sozinhos **não ocultam** itens sem saldo do retorno do Horus.

2. **Parâmetros `AC_*` (`AC_COD_EMPRESA`, `AC_COD_FILIAL`, `AC_LOCAL_ESTOQUE` — Filtro de Acervo sem Saldo)**:
   - Instruem o Horus a **restringir o acervo retornado** apenas aos itens que possuem saldo disponível naquela Empresa/Filial/Local.
   - **NÃO devem ser enviados globalmente** para todos os módulos internos em `busca_acervo_b2b`, pois rotinas como Dropship Sync, Bookinfo Hub, Order Intake e consulta direta de produto precisam enxergar o item mesmo quando o saldo for `0` (para apontar falta ou zerar vitrine).
   - **DEVEM ser enviados EXCLUSIVAMENTE na Pesquisa da Storefront** ([`_fetch_from_horus_storefront`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/api/storefront.py) quando `search_type == "SEARCH"` e `settings.horus_hide_zero_balance == True`), **em conjunto** com os parâmetros `SD_*`, acompanhados da trava defensiva que ignora itens com `SALDO_DISPONIVEL <= 0` na listagem da busca.

---

## 🌉 10. API Horus Complementar & Agente Bridge (`HorusAPIBridge.exe`) + Droplet Dedicado

> [!IMPORTANT]
> **O Agente Bridge (`tools/horus-api-bridge-windows/`) é a solução oficial para sellers que não conseguem liberar portas de firewall (`8060` da API Horus ou `1433` do SQL Server) e para disponibilizar uma API Horus B2B pública/paralela padronizada.**

### Diretrizes Arquiteturais Mandatórias:
1. **Identidade e Licenciamento (Padrão PDV Offline)**:
   - O executável (`HorusAPIBridge.exe`) utiliza obrigatoriamente a **Logo Roxa Oficial do Horus B2B** (`horus_icon.ico` + Base64 embutido).
   - Habilitação controlada no Painel Master (`module_horus_api_bridge` / `horus_bridge_enabled`) com **Chave de Licença Criptográfica HMAC-SHA256 (`HBRI1.<payload>.<sig>`)** e data de validade (`horus_bridge_expires_at`).
2. **Comunicação Reversa (Zero Portas Abertas no Firewall do Cliente)**:
   - O `.exe` abre conexão de saída (HTTPS/443) com o Gateway Cloud e conversa internamente na rede local com `http://localhost:8060/Horus/api/TServerB2B/` e com o SQL Server local (`1433` via `pytds` puro Python, sem depender de ODBC).
   - **Compressão GZIP** em payloads de retorno e respeito rigoroso a `OFFSET`/`LIMIT` (`horus_legacy_pagination`), `SD_*` e `AC_*`.
   - **Segurança SQL**: O `.exe` nunca executa strings SQL abertas vindas da internet; apenas responde aos endpoints complementares homologados (`Busca_TitulosFinanceiros`, `Busca_ResumoFinanceiroCliente`, `Busca_PedidosDBM`, `Busca_NotasFiscaisSQL`).
3. **Execução como Serviço do Windows (`.bat`)**:
   - Deve manter os scripts `GERAR_EXECUTAVEL_HORUS_BRIDGE.bat`, `INSTALAR_SERVICO_WINDOWS.bat` (modo `--service` em background no boot do Windows) e `INICIAR_HORUS_API_BRIDGE.bat`.
4. **Suporte a Droplet Dedicado (`SERVER_ROLE=horus_api_only`)**:
   - Quando configurado `SERVER_ROLE=horus_api_only` no `.env` de um Droplet dedicado na DigitalOcean, o backend desativa o APScheduler e sobe exclusivamente as rotas do Gateway da API Horus Complementar (`/Horus/api/TServerB2B/*`, `/horus-api-bridge/*` e `/health`), isolando 100% a carga de API externa do servidor principal.

---

## 🔠 11. Padrão Obrigatório de Caixa Alta (`UPPERCASE`) em Rotinas de Integração

> [!IMPORTANT]
> **Toda e qualquer rotina de integração (Hórus ERP, Erdos Dropship, Bookinfo, etc.) que for CADASTRAR algo novo ou ATUALIZAR registros (clientes, endereços, pedidos de remessa, pedidos de venda, itens, observações, status) DEVE OBRIGATORIAMENTE enviar todos os dados textuais em CAIXA ALTA (tudo maiúsculo / `.upper()`).**

### Diretrizes Mandatórias:
1. **Cadastros e Atualizações de Clientes e Endereços (`InsAltCliente`, `InsAltEndCliente`, etc.)**:
   - Nome/Razão Social (`NOM_CLI`), Logradouro (`DESC_ENDERECO`), Número (`NUM_END`), Complemento (`COM_ENDERECO`), Bairro (`NOM_BAIRRO`), Cidade (`NOM_LOCAL`), UF (`SIGLA_UF`), Nome do Estado (`NOME_UF`), País (`NOM_PAIS`: `"BRASIL"`) e Responsável (`NOM_RESP`) devem sempre ser normalizados com `.strip().upper()` antes do envio.
2. **Envio de Pedidos e Itens (`InsPedidoVenda`, `InsItensPedidoVenda`, `AltStatus_Pedido`, `Pular_expedicao`, etc.)**:
   - Tanto no pedido de entrega/remessa ao consumidor final quanto no pedido de venda (ex: venda ERDOS), todos os campos de texto — como `COD_PEDIDO_ORIGEM`, `OBS_PEDIDO`, `ID_GUID`, `FRETE_EMIT_DEST`, `STA_PEDIDO` e `BARRAS_ISBN` — devem ser enviados integralmente em CAIXA ALTA.
3. **Helper de Sanitização**:
   - Sempre aplicar sanitização `.upper()` em dicionários de parâmetros (`payload`) de criação/atualização antes da chamada HTTP ao integrador externo.

---

## 💬 12. Padrão Obrigatório de Comunicação, Retornos de API e Transparência Clara do Motivo de Erro

> [!IMPORTANT]
> **REGRA ARQUITETURAL MANDATÓRIA: Todo e qualquer retorno de erro (Backend e Frontend) DEVE informar claramente o motivo real do erro.**
> 1. **Proibição Absoluta de Erros Silenciosos (`Silent Fail`)**:
>    - É **terminantemente proibido** capturar exceções de banco de dados, API externa (Horus REST, Horus SQL, Cora, Vindi, Sefaz, etc.) ou validação com `except Exception: return []` / `pass` e devolver lista vazia (`HTTP 200`) fingindo que "não há registros no período". Se a consulta falhar, o sistema deve tentar o fallback homologado (ex: Horus SQL ↔ Horus REST) e, se indisponível, retornar erro explícito informando exatamente qual serviço falhou e por quê.
> 2. **Proibição de Mensagens Genéricas Vagas sem Causa**:
>    - Nunca retorne frases genéricas cegas como *"Não foi possível concluir sua solicitação neste momento"* ou *"Alguns campos obrigatórios não foram preenchidos"* sem explicitar **quais campos falharam** ou **qual foi o motivo real da falha**.
>    - Em erros de validação (`HTTP 422`), o retorno `detail` deve listar claramente os campos e o motivo (ex.: `"Campos inválidos ou obrigatórios: data_vencimento (formato inválido), cliente_id (obrigatório)"`).
>    - Em erros de integração ou processamento (`HTTP 400` / `500` / `502`), o `detail` deve informar de forma clara e direta o motivo real (ex.: `"Falha ao consultar Notas Fiscais no Horus: A API Horus REST (walianca-editora.dalla.srv.br:8060) não respondeu (timeout/conexão recusada) e o SQL Server retornou: ..."`).

### Diretrizes Mandatórias por Camada de Público:
1. **Consumidor Final (`Customer` — Storefront B2C, Checkout, Portais de Escolas/Eventos, Links de Pagamento e Webhooks de Retorno)**:
   - **Proibição de Jargões Técnicos e Nomes de Gateways/Integradores**:
     - O consumidor final **não sabe e não precisa saber** o que é *Vindi*, *Yapay*, *Efí*, *Cora*, *Cielo*, *Rede*, *Horus*, *Tray*, *Webhook*, *Token* ou *Sandbox*.
     - Nos componentes de loja e checkout (ex.: `B2COpenStorefront.tsx`), nunca utilize rótulos como *"Checkout Express Vindi"*, *"Link Seguro Vindi"* ou *"QR Code • Efí"*. Utilize sempre termos orientados à experiência de compra: **"Checkout Rápido"**, **"Identificação Rápida por CPF"**, **"Ambiente Seguro de Pagamento"**, **"Pagamento Online Seguro"**, **"Liberação Imediata • QR Code"** e **"Aprovação Imediata"**.
   - **Mensagens de Erro Claras na API Pública**:
     - Qualquer falha de validação ou recusa de pagamento deve informar claramente ao comprador o motivo prático (ex.: *"Cartão recusado pelo banco emissor — verifique os dados do cartão ou tente outra forma de pagamento"*, *"CEP ou endereço incompleto"*), sem expor nomes de gateways internos.
   - **Redirecionamento Inteligente em Endpoints de Retorno / Webhook**:
     - Caso o navegador do consumidor acesse diretamente uma rota de retorno ou webhook (via `GET` ou `POST` com `Accept: text/html`, como `/api/b2c/webhooks/vindi`), o sistema **nunca** deve exibir JSON cru ou `{"detail": "Method Not Allowed"}`. Deve processar a confirmação silenciosamente e apresentar uma tela amigável redirecionando automaticamente o cliente de volta para a **página inicial da loja**.

2. **Lojista (`Seller` — Painel Administrativo da Loja / Operação Comercial)**:
   - **Transparência Total do Motivo do Erro + Ação Prática**:
     - Ao tratar erros no painel administrativo (`Seller`), a mensagem deve SEMPRE informar **exatamente o motivo do erro** (qual campo, qual serviço/banco falhou e a razão retornada) acompanhado de como resolver.
     - Exemplo correto: *"Não foi possível consultar o Horus REST (walianca-editora.dalla.srv.br:8060 — conexão recusada). Verifique se o serviço TServerB2B está ativo na porta 8060 ou utilize a conexão Horus SQL Direct."*

3. **Ambiente `Master` (Super Admin / Engenharia / Homologação Técnica)**:
   - **Diagnóstico Técnico Completo e Auditoria**:
     - Informações técnicas aprofundadas (códigos de retorno de APIs externas, endpoints chamados, status HTTP, payloads sanitizados para auditoria e logs de integração) devem estar sempre visíveis e detalhadas para diagnóstico imediato.

---

## 🕒 13. Padrão Obrigatório de Fuso Horário (`America/Sao_Paulo` — Horário Oficial de Brasília `UTC-3`)

> [!IMPORTANT]
> **Todas as camadas da arquitetura (Sistema Operacional Linux, Banco de Dados PostgreSQL, Pool de Conexões SQLAlchemy, Relatórios Excel/PDF e Interfaces Frontend) DEVEM operar rigorosamente no Horário Oficial de Brasília (`America/Sao_Paulo` / `UTC-3`).**

### Diretrizes Arquiteturais Mandatórias:
1. **Sistema Operacional e Banco de Dados PostgreSQL (Local e Produção)**:
   - O servidor Linux deve manter `timedatectl set-timezone America/Sao_Paulo`.
   - O banco PostgreSQL (`cronuz_b2b`) e o usuário `cronuz_admin` devem ter `timezone = 'America/Sao_Paulo'` configurado permanentemente (`ALTER DATABASE cronuz_b2b SET timezone TO 'America/Sao_Paulo'; ALTER ROLE cronuz_admin SET timezone TO 'America/Sao_Paulo';`).
2. **Pool de Conexões SQLAlchemy (`backend/app/db/session.py`)**:
   - O `create_engine` deve obrigatoriamente incluir `connect_args={"options": "-c timezone=America/Sao_Paulo"}` e `os.environ["TZ"] = "America/Sao_Paulo"`, garantindo que toda sessão de banco de dados retorne e interprete `DateTime(timezone=True)` no horário de Brasília.
3. **Formatação em Relatórios e Exportações (`strftime`)**:
   - Antes de formatar qualquer `datetime` no backend para exibição textual, JSON formatado, Excel (`.xlsx`) ou PDF (`.pdf`), deve-se converter explicitamente para `BRT_TZ = timezone(timedelta(hours=-3))` (`dt.astimezone(BRT_TZ)`), evitando que carimbos em UTC (`+00:00`) sejam impressos com 3 horas a mais.

---

## 🏦 14. Arquitetura Oficial de Conciliação Financeira Horus ERP (Motor Dinâmico De/Para, Schema SQL Server e Proibição de Redundâncias)

> [!IMPORTANT]
> **PROIBIÇÃO ABSOLUTA DE REDUNDÂNCIAS EM CONCILIAÇÃO FINANCEIRA**:
> **NUNCA crie novas telas, rotas ou arquivos de API separados para novos formatos de planilhas financeiras (cartões, eventos/bienais, adquirentes, marketplaces, boletos ou extratos).**
> Toda evolução futura — seja conciliação por **Número de Lançamento (`NRO_LANCTO_CRECEBER`)**, **Nota Fiscal (`NRO_NOTA_FISCAL` / `COD_NF`)**, **Pedido Horus (`COD_PED_VENDA`)**, **Pedido Web/Ponte (`COD_PEDIDO_ORIGEM`)**, **Valor + Data**, **CPF/CNPJ + Valor** ou **Múltiplas Referências** — deve ser evoluída **exclusivamente dentro do Motor Dinâmico Oficial** ([`horus_dynamic_reconciliation.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/api/horus_dynamic_reconciliation.py) e [`conciliador-padrao/page.tsx`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/frontend/src/app/%28dashboard%29/horus-direct/conciliador-padrao/page.tsx)).

### 1. Convivência Isolada por Cliente (`cmp_settings`):
1. **Módulo Legado / Dedicado (`horus_sql_feature_baixa_vindi`)**:
   - Rota Frontend: `/horus-direct/financeiro-vindi`
   - Backend: [`backend/app/api/horus_financial.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/api/horus_financial.py)
   - Mantido intacto para clientes já em operação legada (Shopee/Vindi/TikTok fixos), sem sofrer alterações estruturais que afetem quem já está usando.
2. **Módulo Oficial Padronizado — Conciliador Dinâmico & Construtor de Modelos (`horus_sql_feature_conciliador_padrao`)**:
   - Rota Frontend: `/horus-direct/conciliador-padrao` ([`conciliador-padrao/page.tsx`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/frontend/src/app/%28dashboard%29/horus-direct/conciliador-padrao/page.tsx))
   - Backend: [`backend/app/api/horus_dynamic_reconciliation.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/api/horus_dynamic_reconciliation.py)
   - Modelo de Dados PostgreSQL: tabela `horus_reconciliation_templates` ([`horus_reconciliation_template.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/models/horus_reconciliation_template.py)) + histórico de fechamentos em `horus_reconciliation_closings` ([`horus_reconciliation_closing.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/models/horus_reconciliation_closing.py)).
   - Permite criar, editar, clonar e migrar **N modelos por cliente** (1 Planilha ou 2 Planilhas Ponte), mapeando colunas ("De → Para"), regra de extração (`AUTO`, `DIGITS_ONLY`, `AFTER_HASH`, `EXACT`, `REGEX`), parâmetros bancários próprios por modelo (`forma_pagto`, `forma_pagto_credito_maior`, `banco`, `agencia`, `conta`, `carteira`) e modo de baixa (`CHANNEL_DATE`, `SPECIFIC_DATE`, `BORDERO_OPEN`).

### 2. Regras de Leitura de Planilhas e Validação de Upload:
- Sempre validar uploads de planilhas com `validate_file_size_and_extension(file, category="sheet")` e `await read_file_safely(file, max_size_bytes=MAX_SHEET_SIZE_BYTES)` de [`upload_security.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/core/upload_security.py).
- O parser dinâmico (`_parse_dynamic_channel_file`) suporta tanto planilhas completas de canais quanto **planilhas montadas enxutas** (ex.: apenas `Lançamento` e `Valor`), detectando automaticamente cabeçalhos com ou sem acento/underscore, enriquecendo o nome do cliente (`CLI.NOM_CLI`) e a Nota Fiscal diretamente do Horus ERP quando ausentes na planilha, e calculando automaticamente `Taxa = Valor Bruto Horus - Valor Líquido Planilha` quando a planilha informar apenas o valor líquido recebido.
- Linhas de saída/débito operacional em extratos (como ajustes/reembolsos da Shopee) são deduzidas para que o valor líquido do fechamento bata exatamente com a soma líquida da planilha.

### 3. Schema Oficial do SQL Server do Horus ERP (Contas a Receber & Borderô):
> [!CAUTION]
> **Respeite estritamente os nomes reais das colunas do Horus ERP para evitar erros de SQL em produção:**
- **`LANCTOS_CRECEBER` e `LANCTOS_CRECEBERA` (Espelho de Auditoria)**:
  - Colunas existentes: `NRO_LANCTO_CRECEBER`, `COD_EMPRESA`, `COD_FILIAL`, `COD_CLI`, `COD_PED_VENDA`, `COD_NF`, `COD_BORDERO`, `STA_LANCTO_CRECEBER` (`'AB'` = Aberto, `'PG'` = Pago), `VLR_LANCTO_CRECEBER` (Bruto Original), `VLR_LANCTO_ABATIMENTO` (Taxa / Desconto), `VLR_LANCTO_CORRECAO`, `VLR_LANCTO_TOTAL` (Valor Líquido do Título), `VLR_LANCTO_PAGO`, `DAT_VENC_CRECEBER`, `DAT_PAGTO_CRECEBER`, `DAT_PAGTO_CONTA`, `DAT_ULT_ATL`, `STA_APROVACAO`, `USU_APROVACAO`, `NOM_USUARIO`, `OBS_CRECEBER`.
  - **ATENÇÃO**: Na tabela `LANCTOS_CRECEBER`, a coluna de nota fiscal chama-se **`COD_NF`**. **NÃO existe** coluna `NRO_SEQ_NF` em `LANCTOS_CRECEBER`.
  - **Integridade de FK e Trigger**: `LANCTOS_CRECEBERA` possui a Foreign Key `FK_LANCTOS_CRECEBERA_LANCTOS_CRECEBER1` apontando para `LANCTOS_CRECEBER`. Ao remover parcelas excedentes na unificação, **SEMPRE** consolide primeiro `CONTA_CLIENTE_VINCULACAO`, depois execute `DELETE FROM LANCTOS_CRECEBERA` e só então `DELETE FROM LANCTOS_CRECEBER`. Ao criar lançamento de Crédito Maior separado, **SEMPRE** insira primeiro em `LANCTOS_CRECEBER` e em seguida sincronize `LANCTOS_CRECEBERA`.
- **`NF_MESTRE` (Notas Fiscais)**:
  - Relacionamento com `LANCTOS_CRECEBER`: `NF_MESTRE.COD_PED_VENDA = LR.COD_PED_VENDA AND NF_MESTRE.COD_FILIAL = LR.COD_FILIAL` (com fallback adicional para `LR.COD_NF`), retornando `NRO_NOTA_FISCAL`.
- **`PEDIDOS_VENDA` (Pedidos de Venda)**:
  - Relacionamento com `LANCTOS_CRECEBER`: `PV.COD_PED_VENDA = LR.COD_PED_VENDA AND PV.COD_FILIAL = LR.COD_FILIAL`, retornando `PV.COD_PEDIDO_ORIGEM` (`PEDIDO_WEB`) e `PV.COD_METODO`.
- **`CLIENTES`**:
  - Relacionamento com `LANCTOS_CRECEBER`: `CLI.COD_CLI = LR.COD_CLI`, retornando `CLI.NOM_CLI`.
- **`BORDERO`**:
  - Recebe o fechamento (`COD_EMPRESA`, `COD_FILIAL`, `COD_FORMA`, `COD_BORDERO`, `VLR_TOT_BORDERO`, `VLR_TOT_PAGO`, `STA_BORDERO` `'AP'` ou `'PG'`, `COD_BANCO`, `COD_AGENCIA`, `COD_CONTAC`, `NRO_CARTEIRA`, `DAT_GERACAO`, `DAT_PAGAMENTO`), vinculado aos títulos via `UPDATE LANCTOS_CRECEBER SET COD_BORDERO = ...` e auditado em tempo real no banco PostgreSQL do Cronuz (`horus_reconciliation_closings`).

---

## 🛒 15. Integrações Marketplace — Arquitetura Unificada, Fila de Processamento Assíncrona e Padrão de Conectores

> [!IMPORTANT]
> **REGRA ARQUITETURAL MANDATÓRIA PARA TODOS OS MARKETPLACES (`MERCADOLIVRE`, `ESTANTEVIRTUAL`, `SHOPEE`, `AMAZON`, `MAGALU`, `TIKTOK`, `AMERICANAS`)**:
> **NUNCA construa integrações de marketplace isoladas ou síncronas que travem requisições HTTP ao publicar ou atualizar centenas/milhares de livros.**
> Toda integração de marketplace (incluindo a evolução do Mercado Livre e a implementação da Estante Virtual, Shopee e próximos canais) DEVE seguir estritamente o **Motor Unificado de Marketplaces com Fila de Processamento Assíncrona (`Marketplace Pipeline & Queue Architecture`)** descrito abaixo.

### 1. Os 4 Pilares de Padronização Obrigatória

```mermaid
flowchart LR
    subgraph SellerUI["1. Hub Marketplaces UI (Alt+1..4)"]
        S1["Seleção de Canal & Auth"]
        S2["Ativação de Produtos (1 ou Lote)"]
        S3["Grade de Estoque & Preços"]
        S4["Pedidos, Etiquetas & Horus"]
    end

    subgraph CoreEngine["2. Motor Central & Fila PostgreSQL"]
        Conn[("Conexão Padronizada\n(OAuth2 / JWT 24h)")]
        List[("Espelho de Anúncios\n(Estado Vivo: Preço/Estoque)")]
        Queue[("Fila de Processamento\nmkt_sync_queue\n(PUBLISH / STOCK / PRICE)")]
        Ord[("Espelho de Pedidos\nIdempotência & Máquina Estados")]
    end

    subgraph Workers["3. Worker Assíncrono & Adaptadores"]
        W["Queue Consumer\n(Rate Limit + Batch/Unitário)"]
        AdML["Adapter Mercado Livre"]
        AdEV["Adapter Estante Virtual"]
        AdSH["Adapter Shopee / Outros"]
    end

    SellerUI --> CoreEngine
    Queue --> W
    W --> AdML
    W --> AdEV
    W --> AdSH
```

#### Pilar A — Padronização de Autenticação e Conexão (`App Connection Layer`)
Todo conector de marketplace deve implementar uma interface única de autenticação e renovação automática de credenciais antes de qualquer chamada externa:
1. **Suporte aos 2 Modelos Oficiais de Auth**:
   - **`OAUTH2_CODE_REFRESH`** (Ex.: *Mercado Livre*, *Shopee*, *Magalu*): Fluxo de autorização com `app_id` / `client_secret` (suportando App Global Cronuz ou App próprio do Seller), troca de `code` por `access_token` + `refresh_token`, e renovação preventiva automática quando faltar menos de 10 minutos para expirar.
   - **`CREDENTIALS_BEARER_JWT`** (Ex.: *Estante Virtual*): Login automatizado via `POST /auth/login` (`email` + `password`) + `id_vendedor` fixo, armazenando o `auth_token` (válido por 24h) em cache no banco e renovando-o automaticamente antes do vencimento ou em caso de `HTTP 401`.
2. **Estrutura Padronizada de Configuração (`preset_config`)**:
   - Todo marketplace deve utilizar o mesmo contrato de regras de negócio no JSON de preset:
     - `price_rule_type` (`PERCENTAGE` | `FIXED`), `price_rule_value`, piso mínimo do canal (ex.: `R$ 6,00` na EV, taxa fixa `< R$ 79` no ML);
     - `min_stock_buffer` (estoque de segurança), `handling_days` / `prazo_postagem` (dias para postagem / encomenda);
     - `default_condition` (`NOVO` / `USADO` — respeitando imutabilidade após publicação quando exigido pelo canal);
     - `default_category_id` e `category_mapping` (De/Para entre categorias locais/Horus e árvore oficial do marketplace);
     - `auto_sync_stock`, `auto_import_orders`, `auto_send_horus_order`, `horus_default_customer_doc`, `horus_default_customer_guid`.

#### Pilar B — Fila de Processamento de Produtos, Preços e Estoques (`mkt_sync_queue` + Estado Vivo)
Quando um Seller seleciona produtos do catálogo/Horus e ativa a integração para o **Mercado Livre**, **Estante Virtual** ou **Shopee** (ou quando o *Delta Sync* detecta mudança de saldo/preço no Horus ERP), o sistema **NUNCA** deve processar listas longas de forma síncrona na thread da API:
1. **Tabela de Estado Vivo do Anúncio (Vínculo Permanente Produto ↔ Canal)**:
   - Armazena para cada produto integrado no canal: `company_id`, `channel` (`mercadolivre`, `estantevirtual`, `shopee`, etc.), `product_id`, `sku` (`codigo` único no vendedor), `ean_gtin` / `isbn`, `horus_cod_item`, `external_item_id`, `condition` (`NOVO`/`USADO`), `base_price` (`valor_de`), `channel_price` (`valor_por`), `current_stock`, `last_synced_stock`, `last_synced_price`, `status` e `last_synced_at`.
   - É esta tabela que garante a memória permanente do que já está publicado para futuras atualizações rápidas de preço (`SYNC_PRICE`) e estoque (`SYNC_STOCK`).
2. **Tabela de Fila de Processamento (`mkt_sync_queue`) com Drenagem/Eliminação Automática**:
   - Sempre que um produto é marcado para publicar ou sofre alteração de preço/saldo, um registro é enfileirado em `mkt_sync_queue`:
     - `id`, `company_id`, `channel` (`mercadolivre`, `estantevirtual`, `shopee`), `listing_id`, `sku`, `isbn_ean`;
     - `operation`: `PUBLISH_PRODUCT` (criação inicial), `UPDATE_PRODUCT` (dados cadastrais), `SYNC_STOCK` (atualização de saldo), `SYNC_PRICE` (atualização de preço `valor_de`/`valor_por`), `REMOVE_PRODUCT` (zerar estoque/pausar);
     - `priority`: `10` (Estoque/Venda imediata), `20` (Preço), `30` (Publicação de catálogo em massa);
     - `payload_json`: Snapshot pronto com os dados sanitizados necessários para o envio;
     - `status`: `PENDING`, `PROCESSING`, `RETRY`, `FAILED`;
     - `attempts`, `max_attempts` (default `3`), `next_run_at`, `error_message`, `created_at`.
   - **Deduplicação na Entrada (`Upsert Queue`)**: Se já houver um item `PENDING` para o mesmo `(company_id, channel, sku, operation)`, o sistema apenas atualiza o `payload_json` existente em vez de duplicar linhas na fila.
   - **Consumo Inteligente (Unitário vs. Lote) e Eliminação Pós-Sucesso**:
     - O Worker consome a fila em background:
       - Para operações que exigem envio **1 a 1** (ex.: `POST /produtos` na Estante Virtual ou `POST /items` no Mercado Livre), processa em fatias controladas respeitando o *Rate Limit* do canal.
       - Para operações que suportam **Lote / Batch** (ex.: `PUT /estoques` e `PUT /precos` na Estante Virtual), agrupa todos os itens `PENDING` daquele seller e dispara uma única chamada em lote.
     - **Eliminação da Fila (`Queue Drain`)**: Assim que o item é processado com sucesso (`HTTP 200/201`), o Worker atualiza `last_synced_stock` / `last_synced_price` / `status` na tabela de anúncios, grava o resumo consolidado no log de auditoria e **elimina (DELETE) o registro concluído da fila `mkt_sync_queue`**, mantendo a tabela de fila enxuta, rápida e contendo apenas o que está pendente ou com erro para retentativa.
3. **Regra Obrigatória da Origem dos Produtos e Sincronização de Estoque Dual (`HORUS_ERP` vs. `CRONUZ_LOCAL` — Zero Redundância)**:
   Todo marketplace (`Mercado Livre`, `Estante Virtual`, `Shopee`, etc.) deve operar de forma transparente e padronizada para **ambos os perfis de Seller** (definidos no Módulo 1 do Master: `module_horus_erp` vs. `module_b2b_native`):
   - **Perfil 1 — Seller Integrado ao Horus ERP (`company.module_horus_erp == True` ou `settings.horus_enabled == True`)**:
     - **Origem do Envio/Publicação de Produtos**: A busca de candidatos para publicação (`catalog-candidates`) consulta **diretamente o Horus ERP** (`HorusProducts.busca_acervo_b2b` com `id_doc`, `id_guid`, `SD_COD_EMPRESA`, `SD_COD_FILIAL`, `SD_LOCAL_ESTOQUE` e paginação `OFFSET/LIMIT` respeitando `horus_legacy_pagination`), montando a capa a partir de `cover_image_base_url/{isbn}.jpg` e enviando os livros selecionados para a fila `mkt_sync_queue` do marketplace.
     - **Job de Atualização de Estoque e Preço por Últimas Movimentações (`DATA_INI` → `DATA_FIM`)**:
       - Em vez de consultar item a item repetidamente, o job coleta do Horus **apenas as últimas movimentações** na janela incremental `DATA_INI` → `DATA_FIM` (em horário de Brasília `America/Sao_Paulo`, formato `dd/mm/yyyy HH:MM:SS`, via endpoint `Estoque` por `COD_ITEM` e/ou lote `Busca_AcervoB2B` por `BARRAS_ISBN`, respeitando `SD_*` e `OFFSET/LIMIT`).
       - Quando acionado manualmente com `force_all=True`, consulta em lote (`chunks` de ISBNs) todos os anúncios ativos do seller no Horus.
       - O saldo coletado do Horus alimenta simultaneamente o espelho do anúncio (`ev_listings`, `meli_listings`) e a fila `mkt_sync_queue` (`SYNC_STOCK` / `SYNC_PRICE`), que dispara o envio ao marketplace (em lote `PUT /estoques` e `PUT /precos` na Estante Virtual ou `PUT /items/{id}` no Mercado Livre) e elimina os registros concluídos da fila.
   - **Perfil 2 — Seller que Utiliza Somente o Cronuz Nativo (`company.module_b2b_native == True` e `not settings.horus_enabled`)**:
     - **Origem do Envio/Publicação de Produtos**: Coleta os produtos, preços, saldos, capas, categorias e marcas **diretamente da tabela nativa `prd_product`** do Cronuz e envia para a fila `mkt_sync_queue` do marketplace.
     - **Job de Atualização de Estoque e Preço Local (`prd_product` → Marketplace)**:
       - O job lê em uma única query SQL os produtos da tabela `prd_product` vinculados aos anúncios (`product_id`, `sku` ou `ean_gtin`/`isbn`), compara `prd_product.stock_quantity` e `prd_product.base_price` / `promotional_price` com `last_synced_stock` e `last_synced_price` do anúncio e, havendo diferença, enfileira em `mkt_sync_queue` e sincroniza com o marketplace, eliminando da fila após o sucesso.

#### Pilar C — Padronização de Recebimento de Pedidos, Estoque Cruzado e Envio ao Horus ERP
1. **Recepção Unificada (Webhook Push + Polling)**:
   - Todo pedido recebido de qualquer marketplace (`POST /pedido` e `PUT /pedido` na Estante Virtual, `orders_v2` no Mercado Livre, Webhook Shopee) passa pelo mesmo fluxo padronizado:
     - **Idempotência Estrita**: Pedidos ou atualizações de status repetidos são detectados por `(company_id, channel, external_order_id)` e ignorados sem duplicar registros em `ord_order`.
     - **Ordem Cronológica e Máquina de Estados**: Não aceita atualização (`PUT`) de pedido cujo cadastro inicial (`POST`) ainda não exista, e valida transições permitidas (`PROCESSING -> STANDBY -> SENT / CANCELED`).
     - **Estoque Cruzado Multi-Canal (Anti-Overselling)**: Ao confirmar um pedido em qualquer marketplace, o sistema abate o estoque local imediatamente e **enfileira automaticamente um `SYNC_STOCK` prioritário (`priority=10`)** para atualizar o saldo daquele SKU nos demais marketplaces ativos do seller.
2. **Expedição, Rastreio, Cancelamento e Etiquetas (`MLE` / `Mercado Envios`)**:
   - Atualização de envio padronizada informando código de rastreio (Correios) ou URL de transportadora (respeitando travas específicas do conector, como na Estante Virtual onde `rastreio` e `url_rastreio` são mutuamente exclusivos no status `SENT`).
   - Emissão de etiquetas oficiais em PDF (individual ou em lote, como `GET /etiquetas?ids=...` para até 25 pedidos Magalu Entregas na Estante Virtual ou `shipment_labels` no Mercado Livre).
3. **Integração Horus ERP em `UPPERCASE` (Regra 11)**:
   - O envio de clientes (`InsAltCliente`, `InsAltEndCliente`), capa de pedido (`InsPedidoVenda`) e itens (`InsItensPedidoVenda`) para o Horus ERP utiliza prefixo padronizado por canal (`ML...`, `EV...`, `SH...`), metadados de nota fiscal (`cnpj_instituicao_financeira`, `codigo_autorizacao`, `bandeira`, `e2e_id_pix`) e converte **100% dos campos textuais para CAIXA ALTA (`.strip().upper()`)**.

#### Pilar D — Governança de Módulos pelo Master (`cmp_company`), Menu Lateral `Marketplace` e Ergonomia de 4 Etapas (`Alt+1` a `Alt+4`)
1. **Habilitação Exclusiva por Módulo no Ambiente Master (Padrão Existente do Projeto)**:
   - Todo marketplace segue exatamente a arquitetura de módulos já existente no Cronuz B2B (sem criar mecanismos paralelos):
     - **Banco & Schemas (`cmp_company`)**: Cada marketplace possui sua flag booleana dedicada em [`models/company.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/models/company.py) e [`schemas/company.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/schemas/company.py) (ex.: `module_mercadolivre`, `module_estantevirtual`).
     - **API de Empresas & Permissões de Usuários ([`api/companies.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/api/companies.py) e [`userPermissionsConfig.ts`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/frontend/src/app/%28dashboard%29/companies/%5Bid%5D/users/userPermissionsConfig.ts))**: Registrado em `ModuleUpdate` e mapeado em `MODULE_TO_USER_PERMISSIONS` para liberar automaticamente a permissão aos usuários do Seller quando ativado pelo Master.
     - **Painel Master de Módulos ([`companies/[id]/modules/page.tsx`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/frontend/src/app/%28dashboard%29/companies/%5Bid%5D/modules/page.tsx)) e Métricas ([`api/dashboard.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/api/dashboard.py))**: O Master ativa/desativa individualmente quais marketplaces o Seller contratou, e `/dashboard/metrics` retorna as flags ativas para o frontend.
     - **Menu Lateral Unificado `Marketplace` ([`Sidebar.tsx`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/frontend/src/components/Sidebar.tsx))**: Quando pelo menos um marketplace está habilitado pelo Master para o Seller, a Sidebar exibe o menu expansível **`Marketplace`**, listando dinamicamente em `subItems` apenas os canais contratados e ativos naquele Seller (ex.: `Mercado Livre` se `module_mercadolivre` estiver ativo; `Estante Virtual` se `module_estantevirtual` estiver ativo).
2. **Jornada Padronizada de 4 Etapas (`Alt+1` a `Alt+4` — Estilo Access Moderno)**:
   - Toda tela de marketplace deve seguir o mesmo layout moderno de 4 etapas e navegação estilo planilha Excel (`↑`, `↓`, `Enter`, `F2`, `Esc`) com navegador de registros (`|< < Registro X de N > >|`):
     - **Etapa 1 (`Alt+1` — Conexão, Credenciais & Regras)**: Autenticação (OAuth2 ou Login/Token 24h), regras de preço (`CurrencyInput`), buffer de estoque, prazo de postagem e De/Para de categorias.
     - **Etapa 2 (`Alt+2` — Publicar do Catálogo / Horus para a Fila)**: Seleção unitária ou em massa de produtos do Horus/Catálogo enviando para a **Fila de Processamento (`mkt_sync_queue`)**.
     - **Etapa 3 (`Alt+3` — Planilha de Anúncios, Fila, Preços & Estoque)**: Grade de alta densidade exibindo os anúncios ativos, status da fila `mkt_sync_queue`, edição rápida de preço/estoque e gatilho de *Delta Sync*.
     - **Etapa 4 (`Alt+4` — Pedidos, Rastreio, Etiquetas & Horus ERP)**: Lista de pedidos do canal, envio 1-clique ao Horus ERP em `UPPERCASE`, modal de rastreio/cancelamento e impressão de etiquetas PDF.

---

## 🛒 15. Arquitetura Dual de Integração de Pedidos com o Horus ERP (B2B `ID_GUID` vs. API Padrão Horus `TServerB2B`)

> [!IMPORTANT]
> **REGRA ARQUITETURAL MANDATÓRIA: O Cronuz B2B opera com DOIS modelos distintos e totalmente isolados de integração de pedidos com o Horus ERP.**
> **NUNCA misture nem descaracterize o fluxo de um modelo ao dar manutenção no outro.**

### Modelo 1 — Integração Horus B2B (`ID_GUID` — Storefront B2B & Pedidos Digitados no Painel do Seller)
- **Onde é utilizado**:
  - Storefront B2B (`/store/*`, carrinho B2B, consignação B2B);
  - Digitação manual de pedidos B2B pelo painel do Seller (`/orders/new`, `/orders`);
  - Operações B2B nativas gerenciadas por [`horus_orders.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/integrators/horus_orders.py).
- **Como funciona (Intacto e Imutável)**:
  - Baseado na identificação do cliente B2B via **`ID_GUID`** e `CNPJ_DESTINO`, utilizando as rotinas de carrinho/pedido B2B do Horus (`InsPedidoVendaB2B`, `InsItensPedidoB2B`, políticas comerciais e descontos de cliente B2B).
  - **Regra de Ouro**: Qualquer evolução na integração B2C ou de Marketplaces **NÃO deve alterar** o comportamento existente do Storefront B2B nem da digitação de pedidos B2B pelo painel do Seller.

---

### Modelo 2 — Integração via API Padrão do Horus (`TServerB2B` sem `ID_GUID` — Storefront B2C, E-commerce & Marketplaces)
- **Referência Oficial**: Documentação Postman Horus (`SW7ey5A8`) e arquitetura homologada de [`HorusClient.php`](file:///Users/licivandosilva/Documents/Dev/cronuz/app/Integrators/Horus/HorusClient.php) + [`HorusOrder.php`](file:///Users/licivandosilva/Documents/Dev/cronuz/app/Integrators/Horus/HorusOrder.php) + [`FromTo.php`](file:///Users/licivandosilva/Documents/Dev/cronuz/app/Integrators/FromTo.php).
- **Onde é utilizado**:
  - Storefront Aberto B2C (`/b2c-storefront/orders`, `_send_b2c_order_to_horus` em [`b2c_storefront.py`](file:///Users/licivandosilva/.gemini/antigravity/scratch/cronuz-b2b/backend/app/api/b2c_storefront.py));
  - Integrações de E-commerce e Marketplaces que utilizam a API Padrão do Horus.
- **Diretrizes Técnicas Obrigatórias da API Padrão do Horus**:
  1. **NÃO exige `ID_GUID` e NÃO exige `COD_PARAM_FISCAL`**:
     - Na API Padrão do Horus (`InsPedidoVenda`), **não se envia nem se exige** código de parâmetro fiscal estadual/interestadual (`COD_PARAM_FISCAL` é exclusivo da operação triangular de Dropship Logístico).
  2. **Passo 1 — Cliente (`Busca_Cliente` → `InsAltCliente` → `InsAltTipoCliente`)**:
     - Consulta `Busca_Cliente` passando `CPF` (se `<= 11` dígitos, `TPO_PESSOA = "F"`) ou `CNPJ` (se `14` dígitos, `TPO_PESSOA = "J"`), respeitando `OFFSET=0` e `LIMIT` conforme `horus_legacy_pagination` do seller.
     - Chama `InsAltCliente` enviando em **CAIXA ALTA**:
       - `COD_CLI`: código encontrado em `Busca_Cliente` ou `"NOVO"`;
       - `COD_RESPONSAVEL` (ex.: `"1"`) e `NOM_RESP` (ex.: `"FMZ"`);
       - `NOM_CLI`, `NOM_CONTATO`, `EMAIL`, `TPO_PESSOA`, `CPF`/`CNPJ` e `STA_CONTRIBUINTE = "N"` (para PF).
     - **Tratamento duplo de retorno do `InsAltCliente`**:
       - Quando insere cliente novo, o Horus retorna `COD_CLI` (e opcionalmente chama `InsAltTipoCliente` com `COD_TIPO_CLIENTE` e `STA_DEFAULT="S"`).
       - Quando atualiza cliente existente, o Horus retorna o código na chave **`Cliente`**.
  3. **Passo 2 — Endereço (`InsAltEndCliente`)**:
     - Se `NUM_END` for vazio, `"0"` ou contiver letras, envia `NUM_END = "SN"` e concatena o número original em `COM_ENDERECO`.
     - Envia `COD_CLI`, `COD_TPO_END`, `NOM_PAIS="BRASIL"`, `SIGLA_UF`, `NOME_UF`, `NOM_LOCAL`, `NOM_CONTATO`, `NOM_BAIRRO`, `DESC_ENDERECO`, `NUM_END`, `COM_ENDERECO`, `CEP`, `CEL_ENDERECO`, `STA_DEFAULT="S"`, `STA_VALIDO="S"`.
  4. **Passo 3 — Motor De/Para Obrigatório (`Transportadora`, `Forma de Pagamento` e `Método de Venda`)**:
     - **De/Para de Transportadora (`transport_from_to`)**: Converte o nome do serviço de frete do pedido (ex.: `PAC`, `SEDEX`, `Transportadora Expressa`, `Frete Grátis`) para o `COD_TRANSP` numérico do Horus (com fallback para o `COD_TRANSP` padrão se configurado).
     - **De/Para de Forma de Pagamento (`payment_from_to`)**: Converte o meio de pagamento do pedido (`PIX`, `CREDIT_CARD`, `PAYMENT_LINK`, `COUPON_100`) para o `COD_FORMA` do Horus (com fallback para o `COD_FORMA` padrão).
     - **De/Para de Método de Venda (`method_from_to` / `COD_METODO`)**: Usa o `COD_METODO` padrão configurado ou resolve via De/Para pela origem/canal do pedido.
  5. **Passo 4 — Cabeçalho do Pedido (`InsPedidoVenda`) e Idempotência (`Busca_PedidosVenda`)**:
     - Envia `COD_EMPRESA`, `COD_FILIAL`, `COD_CLI`, `TIPO_PEDIDO_V_T_D` (padrão `"V"`), `OBS_PEDIDO`, `COD_TRANSP`, `COD_METODO`, `COD_TPO_END`, `FRETE_EMIT_DEST`, `DATA_EST_ENTREGA`, `COD_FORMA` (omitido apenas se `TIPO_PEDIDO_V_T_D` for `"D"` ou `"T"`), `QTD_PARCELAS`, `VLR_FRETE`, `NOM_RESP`, `COD_PEDIDO_ORIGEM`, `PRESENTE="N"`.
     - Se o pedido já tiver sido enviado antes, consulta `Busca_PedidosVenda` por `COD_EMPRESA`, `COD_FILIAL`, `COD_METODO` e `COD_PEDIDO_ORIGEM` para recuperar o `COD_PED_VENDA`.
  6. **Passo 5 — Regra de Pedido Zerado (`R$ 0,00` / 100% Cupom) e Itens (`InsItensPedidoVenda`)**:
     - Quando o pedido tem valor líquido `R$ 0,00` (ex.: 100% pago com cupom/vale) ou quando o desconto é `>=` à soma bruta dos itens:
       - **NÃO envia `VALOR_CUPOM_DESCONTO`** no `InsPedidoVenda`;
       - Envia cada item em `InsItensPedidoVenda` com **`VLR_LIQUIDO = 0.10`** (`R$ 0,10` simbólico) para que o Horus aceite o pedido sem rejeitar item zerado.
     - Se qualquer item falhar em `InsItensPedidoVenda`, executa `LimpaItensPedidoVenda` para evitar pedidos parciais no ERP.
  7. **Passo 6 — Status Final e Expedição (`AltStatus_Pedido` + `Pular_expedicao`)**:
     - Avança o status do pedido via `AltStatus_Pedido` (ex.: `STA_PEDIDO = "LEX"`) e, se `pular_expedicao = True`, chama `Pular_expedicao` com `COD_LOCAL`.

---

## 🔒 16. Regra Mandatória de Proteção do Banco SQL Server do Horus ERP (Somente Leitura)

> [!CAUTION]
> **É TERMINANTEMENTE PROIBIDO executar comandos de escrita de dados (`INSERT`, `UPDATE`, `DELETE`, `MERGE`) ou alterações estruturais (`CREATE TABLE`, `ALTER TABLE`, `DROP TABLE`, `TRUNCATE`, `EXEC` de escrita) no banco SQL Server do Horus ERP.**

### Diretrizes Obrigatórias:
1. **Apenas `SELECT` no Horus SQL**:
   - Toda consulta direta ao banco SQL Server do Horus ERP (`HorusSQLClient`) deve utilizar **exclusivamente comandos `SELECT`** (preferencialmente com `WITH (NOLOCK)` para não gerar bloqueios nem impactar o ERP em produção).
   - A única exceção estrutural admissível, somente mediante necessidade técnica comprovada e autorização explícita do usuário, é a criação de `VIEW`s de leitura (`CREATE VIEW`), **nunca** modificando tabelas, índices, triggers ou dados existentes do Horus.
2. **Persistência e Snapshots Exclusivamente no PostgreSQL do Cronuz**:
   - Todo armazenamento de snapshots, congelamento de vendas passadas, relatórios gerenciais, parâmetros de estoque mínimo, metas ou tabelas auxiliares deve ser criado e mantido **exclusivamente no banco PostgreSQL do Cronuz B2B**.
3. **Escrita no Horus Somente via API Oficial (`TServerB2B`)**:
   - Qualquer operação legítima de envio de pedidos, clientes ou conferências ao Horus ERP deve ocorrer exclusivamente pelos endpoints homologados da API REST `TServerB2B` (nunca por `INSERT`/`UPDATE` direto no SQL Server).

---

## 📊 17. Regra Mandatória de Precisão e Validação em Tempo Real de Relatórios do Horus Direct

> [!IMPORTANT]
> **Todo e qualquer relatório ou consulta analítica adicionada ou modificada no Horus Direct — seja de vendas, estoque, fornecedores, compras, consignação, financeiro ou qualquer outro domínio — DEVE ser obrigatoriamente validado contra o Horus ERP para garantir 100% de paridade em tempo real.**
> O usuário deve poder consultar o relatório no **Cronuz B2B (Horus Direct)**, abrir a mesma consulta/relatório dentro do **Horus ERP** e enxergar **exatamente os mesmos números e informações**, sem divergências.

### Diretrizes Obrigatórias Antes e Durante o Desenvolvimento:
1. **Solicitar Evidências e Parâmetros do Horus Antes de Assumir Regras**:
   - **Nunca presuma** filtros, CFOPs, status, datas ou regras de cálculo de cabeça quando o relatório existir no Horus ERP.
   - Antes de implementar ou finalizar qualquer relatório/análise nova, **peça ao usuário o máximo de informações de referência do Horus**, incluindo:
     - **Prints / capturas de tela** (ou exportação) de exatamente como o relatório e os filtros aparecem no Horus ERP;
     - **Período exato** analisado (ex.: data de emissão, data de entrada, data de movimentação ou data de vencimento/baixa);
     - **Empresa, Filial e Local de Estoque** aplicados no filtro;
     - **Regras específicas do relatório no Horus** (ex.: se considera ou exclui devoluções, notas canceladas, transferências entre filiais, consignação, ajustes manuais, CFOPs específicos, valor bruto vs. valor líquido, custo médio vs. último custo);
     - **Totais de conferência** (quantidade de registros, soma de unidades e valor total exibidos no Horus para o mesmo período/filtro).
2. **Consulta em Tempo Real com Paridade Exata (Bate-Bate com o Horus)**:
   - Os relatórios do Horus Direct devem refletir a informação **em tempo real** do Horus ERP (respeitando `SELECT` com `WITH (NOLOCK)`), sem caches obsoletos que mascarem movimentações recentes feitas no ERP.
   - Somente considere um novo relatório ou ajuste como **validado/concluído** após conferir a query SQL diretamente contra o banco do Horus para o mesmo período/filtro do print fornecido e confirmar que os números (totais, quantidades, saldos e valores) **batem exatamente** com o Horus ERP.
3. **Documentar a Regra Validada**:
   - Ao validar a regra exata de cada relatório (tabelas, joins, filtros de status/CFOP e critério de data), deixar explícito nos comentários do código SQL/backend qual critério do Horus foi homologado, evitando que ajustes futuros quebrem a paridade com o ERP.

---

## ⏳ 18. Regra Mandatória para Rotinas Pesadas e Atualizações em Lote: Processamento Seguro, Barra de Carregamento e Fechamento Confirmado

> [!IMPORTANT]
> **Toda e qualquer rotina pesada, atualização em lote ou operação de médio/alto volume (cargas de catálogo de 50k–300k+ itens, atualizações de gavetas/endereçamento, atualizações de estoque/preços/cadastros, importações massivas de planilhas, sincronizações em lote com Horus/Marketplaces, exportações grandes de Excel/relatórios e fechamentos em lote) DEVE OBRIGATORIAMENTE operar em lotes (chunked/paginado) em segundo plano, com barra de carregamento real (`0% → 100%`) e confirmação explícita de concretização segura da operação.**

### Diretrizes Arquiteturais Mandatórias:
1. **Processamento Seguro em Partes (Lotes / Background Worker — Zero `Failed to fetch`)**:
   - **PROIBIDO** executar atualizações ou cargas pesadas dentro de uma única requisição HTTP síncrona (o que causa `Failed to fetch` por timeout de Nginx/navegador, OOM Killer e bloqueios no SQL Server/PostgreSQL).
   - O endpoint de disparo (`POST`) deve validar os parâmetros e responder **imediatamente** iniciando um worker em segundo plano com **lotes controlados** (ex.: `150–500` itens por `UPDATE`/`INSERT` em lote no Horus ou `500–5.000` registros no PostgreSQL, paginação por chave `COD_ITEM > last_id` e retentativa automática em oscilações), `commit` incremental por lote, heartbeat anti-travamento (watchdog) e estado atômico compartilhado (`/tmp/...` via `os.replace` ou tabela de job) acessível por todos os workers Gunicorn.
2. **Visualização Clara de Carregamento na Interface (Barra de Progresso Real)**:
   - Toda carga, atualização ou sincronização em lote deve exibir na UI uma **barra de progresso real (`0% → 100%`)** alimentada por polling do progresso efetivo do backend (nunca spinner cego sem percentual), mostrando:
     - **Percentual concluído** (`%`, mantendo teto em `99%` até o fechamento/commit final);
     - **Contadores reais** (`X de Y registros processados`, atualizados, criados, erros/não encontrados);
     - **Status da etapa** (ex.: *Apurando itens*, *Gravando no Horus*, *Atualizando Cronuz*, *Confirmando fechamento seguro*);
     - **Continuidade e retomada automática**: se o usuário fechar o modal, atualizar a página ou sofrer oscilação momentânea de rede, o processo continua no servidor sem interrupção e a interface reconecta automaticamente à barra de progresso (incluindo banner visível no topo da tela);
     - Opção segura de **Cancelar / Interromper** entre lotes quando aplicável.
3. **Segurança e Certeza na Concretização da Operação (`completed_safely = true`)**:
   - A operação só pode ser marcada como concluída (`status = "completed"`, `completed_safely = true`, `100%`) **após o último lote ser persistido, os totais serem reconciliados/validados no banco e o fechamento ser confirmado**.
   - A interface deve bloquear duplo clique/ações dependentes enquanto o processo estiver rodando e exibir um **card explícito de confirmação de concretização segura** (*"Atualização 100% concluída com segurança — resumo completo dos totais"*) ou, em caso de falha, o **motivo real do erro** para reexecução segura.
4. **Linguagem Limpa para o Seller (Sem Jargão SQL Técnico na UI)**:
   - Nas telas voltadas ao Seller, exibir descrições objetivas e funcionais do que será processado (ex.: *"Importa ISBN, Título, Editora, Categoria e Gavetas."*), **nunca** expondo nomes técnicos de tabelas/colunas SQL (`ITENS_LOCAL`, `NOM_GAVETA`, nome de banco SQL Server, etc.) em textos de interface do usuário final.

---

## 🧭 19. Regra Mandatória de Mensagens de Erro Orientadas ao Usuário (Possíveis Causas e Guia de Correção)

> [!IMPORTANT]
> **Sempre que ocorrer qualquer erro (em APIs, exportações, consultas ao Horus, integrações, formulários ou ações na interface), o sistema DEVE obrigatoriamente retornar e exibir uma mensagem amigável a nível de usuário explicando o que aconteceu, listando as possíveis causas e guiando o usuário sobre como ajustar ou corrigir o problema.**

### Diretrizes Obrigatórias (Backend e Frontend):
1. **Proibição de Mensagens Cruas / Técnicas ao Usuário Final**:
   - **NUNCA** exiba ao usuário apenas erros genéricos ou técnicos crus como `Failed to fetch`, `NetworkError`, `Internal Server Error`, `HTTP 502`, `504 Gateway Timeout`, URLs internas de API ou tracebacks Python/SQL.
2. **Estrutura Padrão de Toda Mensagem de Erro Orientativa**:
   - Toda resposta de erro (tanto gerada no Backend quanto tratada no Frontend em blocos `catch` / `!res.ok`) deve orientar o usuário em linguagem clara com:
     - **Título objetivo**: o que não pôde ser concluído (ex.: *"Não foi possível concluir a exportação da planilha"*).
     - **Explicação simples**: por que isso provavelmente ocorreu (ex.: oscilação momentânea de rede, tempo limite excedido pelo volume muito alto de registros, banco Horus momentaneamente indisponível, sessão expirada ou filtro sem permissão).
     - **Guia prático de correção (Ações recomendadas)**: lista curta e acionável de ajustes que o próprio usuário pode fazer imediatamente (ex.: *"Reduza o período ou filtre por Saldo > 0 / Filial específica"*, *"Para volumes acima de 100.000 linhas, prefira CSV Rápido (Excel Brasil)"*, *"Verifique sua conexão e tente novamente"* ou *"Faça login novamente caso a sessão tenha expirado"*).
3. **Separação de Detalhes Técnicos (Seller vs. Master / Logs)**:
   - O erro técnico original deve sempre ser registrado nos logs do backend (`logger.error(...)`) para auditoria e suporte; na interface do **Seller**, exibe-se apenas o diagnóstico amigável e orientativo (detalhes técnicos só podem aparecer opcionalmente em seção recolhida para perfil `MASTER`).







