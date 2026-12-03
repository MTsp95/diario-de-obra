# Diário de Obra Inteligente (MVP)

MVP de um diário de obra (RDO) com IA, ligado ao cronograma da obra. Montei para eu e um amigo testarmos a ideia
principal, seguindo a especificação funcional, a arquitetura, os protótipos e o plano de desenvolvimento que aprovei
(etapas E1 a E5).

> **Estado do código.** A lógica de planejamento, o agente (validações), o fluxo do RDO e o PDF têm **47 testes
> automáticos** que passam. A **demo** já roda no meu PC e está publicada no Streamlit Community Cloud. O **MVP real**
> (`app/main.py`, com login no Supabase e IA do Gemini) ainda **não foi executado**: `data/supabase_repo.py` e
> `ai/provider.py` foram escritos sem internet e devem pedir pequenos ajustes no primeiro uso. Isso faz parte do
> teste a dois.

## Como foi feito

Eu defini o problema, a especificação funcional, as regras do produto e a ordem de desenvolvimento, e conduzi os
testes com um amigo. O código foi escrito com assistência de IA (Claude); eu revisei e validei o resultado, com
47 testes automáticos.

## O que o MVP faz

- Login por e-mail e senha para os testadores (Supabase Auth).
- Cadastro simples de projeto e **importação do cronograma por Excel/CSV, com prévia e validação** antes de confirmar.
- Linha de Base Inicial (imutável), cronograma vigente, **folgas e caminho crítico** calculados em código.
- Responsável por atividade e quantidade total (opcionais).
- **Conversa com o agente** (texto e fotos): a IA interpreta e propõe, e eu confirmo no painel "O que entendi".
- RDO com todas as seções, revisão manual, alteração pontual por IA, envio para aprovação, aprovação/devolução,
  **bloqueio** do RDO aprovado e **PDF** (fotos no final).
- **Tendência**: só muda com impacto confirmado, calculado pela lógica do cronograma (não soma dias às cegas).
- Tela de acompanhamento: avanço planejado × realizado, desvio, impactos (informado × calculado) e limitações.

## Regras do produto que o código garante (e os testes verificam)

- A IA nunca altera baseline nem cronograma vigente; nada é gravado sem a minha confirmação.
- Atividade que a IA não encontra ou em dúvida: eu escolho; nunca é gravada por suposição.
- Concluir (100%) sempre pede confirmação. Quantidade sem quantidade total **não** vira percentual.
- Avanço abaixo do planejado **não** muda a tendência. Impacto de 3 dias numa atividade com folga pode dar 0.
- Atividade sem relações: folga "não calculada" (o sistema não inventa relações).
- Só RDOs **aprovados** alimentam avanço realizado, impactos e indicadores. Aprovado é imutável (no código e no banco).
- Baseline é imutável (também no banco).

## O que ficou de fora do MVP (continua no escopo, segunda etapa)

Assinaturas/cobrança e painel do proprietário, multiempresa e demais perfis, MS Project e Primavera,
Gantt interativo e várias baselines, áudio, clima automático, RDO retificador, exportação em Excel e em lote,
otimização de fotos, dashboards, riscos, pendências e produtividade, notificações e auditoria, LGPD.

## Decisões que tomei

1. Neste MVP só existe a relação término-início (FS) sem defasagem. Outros tipos/defasagens são aceitos com **aviso** na prévia.
2. Durações e desvios são em **dias úteis** (segunda a sexta). Atividades sem predecessoras começam na data do arquivo.
   Se o cronograma original conta dias corridos, a entrega calculada aqui fica mais tarde.
3. Avanço realizado = média ponderada pela duração das atividades; atividade sem medição conta como 0% (e é sinalizada).
4. Impacto "atraso/antecipação" é informado em dias úteis. Antecipação só reduz o prazo se a lógica do cronograma permitir.
5. Clima é informado manualmente (clima automático é segunda etapa).
6. Data padrão do RDO é o dia útil anterior; retroativo limitado a 30 dias (fixo no código por enquanto).
7. Com um único projeto de teste, nós dois temos todos os perfis (planejador, responsável pelo RDO, aprovador).
   Nada impede que a mesma pessoa preencha e aprove, o que é aceitável só no teste.

## Estrutura

```
app/       telas do Streamlit (main.py é a entrada real; demo.py é a demonstração)
core/      regras de planejamento, SEM IA: calendário, CPM, importação, avanço, tendência
ai/        único ponto de contato com a IA (provider.py), instruções e validação do que a IA devolve
data/      contrato de dados + versão em memória (testes e demo) + Supabase
services/  fluxo do RDO: rascunho, aprovação, consolidação
reports/   PDF e resumo do cronograma
tests/     testes automáticos
exemplos/  cronograma-teste.xlsx e 20 relatos fictícios para medir o agente
schema.sql estrutura do banco (rodar uma vez no Supabase)
```

## Como rodar no meu PC (Windows)

1. Instalar o Python marcando **"Add python.exe to PATH"** e conferir com `python --version`.
2. Abrir um terminal **na pasta do projeto** (a que tem o `requirements.txt`).
3. Opcional, mas recomendado: criar um ambiente separado.
   ```
   python -m venv .venv
   .venv\Scripts\activate
   ```
   O `(.venv)` aparece no começo da linha. A ativação vale só para aquela janela do terminal.
4. Instalar as bibliotecas e rodar os testes (não precisam de internet nem de contas):
   ```
   python -m pip install -r requirements.txt
   python -m pytest -q
   ```
   O esperado é `47 passed`.

No Mac, trocar `python` por `python3` e ativar com `source .venv/bin/activate`.

## Versão demo (abre sem login, sem Supabase e sem Gemini)

```
python -m streamlit run app/demo.py
```

Abre em `localhost:8501`. Para parar: `Ctrl + C` no terminal.

Já vem com um projeto fictício, um cronograma importado e um RDO aprovado, para as telas não começarem vazias.
Dá para criar outro projeto pelo menu lateral (**➕ Novo projeto**) e importar um cronograma próprio.
A IA é **simulada** por palavras-chave (`ai/demo_provider.py`): para ela ligar um relato a uma atividade, o texto
precisa ter palavras do nome da atividade e um sinal de andamento (*iniciamos*, *terminamos*, uma porcentagem ou uma
quantidade). Não é a IA de verdade. Os dados ficam na memória e somem quando o app reinicia; quem abrir o link vê os
mesmos dados. Serve para mostrar o produto, não para trabalhar.

## Como outra pessoa abre (sem saber de programação)

O app é uma página web. Quem for usar só precisa de um **link** e de um navegador (celular, tablet ou PC): não instala
nada. O link vem de publicar o repositório no **Streamlit Community Cloud** (gratuito):

1. Com o código no GitHub, entrar em share.streamlit.io com a conta do GitHub e clicar em *Create app*.
2. Escolher o repositório, a branch `main` e o arquivo de entrada:
   - `app/demo.py` para a **demo** (não precisa de nenhum segredo);
   - `app/main.py` para o **MVP real** (precisa dos segredos de *Settings > Secrets*, ver abaixo).
3. O Streamlit gera um endereço (algo como `nome-do-app.streamlit.app`). Esse é o link para mandar.
4. No MVP real, a pessoa entra com o e-mail e a senha que criei para ela no Supabase.
5. Apps gratuitos podem hibernar por falta de uso: quem abrir pode ter de clicar num botão para acordar o app.
6. Depois de subir uma mudança no GitHub, o app republica sozinho em um ou dois minutos. Se não atualizar,
   usar *Reboot app* no painel do Streamlit.

## Como importar o cronograma

Aceita Excel (.xlsx) ou CSV, com prévia e validação antes de confirmar.

- O cabeçalho **não precisa estar na primeira linha**: o sistema procura nas 30 primeiras linhas a que tenha o código
  e o nome da atividade. Títulos e observações acima são ignorados, e notas depois da última atividade também.
- Colunas reconhecidas (o nome pode variar um pouco, em português ou inglês): código/ID, atividade, início, término,
  duração, predecessoras (também "Predecessoras (ID)"), disciplina, responsável, quantidade total e unidade.
- Predecessoras separadas por `;` ou `,`. Célula vazia, `—` ou `-` significam "sem predecessora".
- Cada atividade precisa de data de início ou de término. Sem predecessoras informadas o sistema **não inventa
  relações**, e a folga não é calculada.
- A planilha-modelo pode ser baixada na própria tela de importação.

## Como colocar o MVP real para funcionar (ordem)

1. **Supabase** (supabase.com): criar um projeto. Em *SQL Editor*, colar o conteúdo de `schema.sql` e rodar **uma vez**.
2. **Usuários**: *Authentication > Users > Add user*: criar os dois testadores (e-mail e senha).
3. **Empresa e perfis**: no fim do `schema.sql` há um bloco de exemplo comentado. Trocar os e-mails e rodar.
4. Se ao entrar aparecer "usuário não vinculado a uma empresa", o passo 3 não foi feito para aquele e-mail.
5. **Gemini**: criar uma chave em aistudio.google.com. Na camada gratuita o conteúdo enviado pode ser usado pelo
   Google, então **uso só dados fictícios** (como os de `exemplos/`).
6. **Segredos**: copiar `.streamlit/secrets.toml.example` para `.streamlit/secrets.toml` e preencher.
   Usar a chave **anon** do Supabase, nunca a `service_role`. O `secrets.toml` já está no `.gitignore`.
   Cuidado: se eu subir arquivos pelo site do GitHub, o `.gitignore` não protege, então **nunca subir o `secrets.toml`**.
7. Rodar local: `python -m streamlit run app/main.py`. Para publicar: Streamlit Community Cloud, apontando para este
   repositório e `app/main.py`, com os mesmos segredos em *Settings > Secrets*.

## Primeiro teste sugerido

1. Criar um projeto e importar `exemplos/cronograma-teste.xlsx`. Conferir na prévia o aviso da A30 (sem relações).
2. Em *Projeto e cronograma*, definir a quantidade total e a unidade de uma atividade, se eu quiser testar % por quantidade.
3. Em *Conversa do dia*, usar os relatos de `exemplos/relatos-teste.md`. Anotar acertos de atividade e perguntas desnecessárias.
4. Revisar em *RDOs*, enviar para aprovação, aprovar, baixar o PDF e ver o *Acompanhamento*.

## Limitações conhecidas

- O Streamlit não funciona offline e precisa de internet no canteiro.
- O nome do modelo Gemini (`GEMINI_MODEL`) e os limites da camada gratuita mudam: conferir no Google AI Studio.
- O projeto gratuito do Supabase pode ser pausado após um período sem uso: conferir a regra vigente.
- `requirements.txt` não fixa versões. Quando o MVP real funcionar, fixá-las (`pip freeze`) para não quebrar com atualizações.
- A data "de hoje" vem do relógio do servidor (no Streamlit Cloud, em UTC), então perto da meia-noite no Brasil pode
  haver diferença de um dia.
- Sem controle de uso da IA por assinatura (vem com o módulo de assinaturas).
- A demo e o MVP real não foram avaliados com muitos usuários: o objetivo é só validar a ideia principal a dois.
