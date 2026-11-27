# Diário de Obra Inteligente: MVP

Versão de teste para duas pessoas, construída conforme a especificação funcional, a arquitetura, os protótipos
e o plano de desenvolvimento aprovados (etapas E1 a E5).

> **Estado honesto do código.** A lógica de planejamento, o agente (validações), o fluxo do RDO e o PDF estão
> cobertos por 38 testes automáticos que passam. **Não foram executados** com Streamlit, Supabase e Gemini reais:
> as telas (`app/`), o acesso ao banco (`data/supabase_repo.py`) e a chamada ao Gemini (`ai/provider.py`) foram
> escritos sem internet e vão revelar pequenos ajustes no primeiro uso. Isso é esperado e é a etapa de teste a dois.

## O que o MVP faz

- Login por e-mail e senha para os testadores (Supabase Auth).
- Cadastro simples de projeto e **importação do cronograma por Excel/CSV, com prévia e validação** antes de confirmar.
- Linha de Base Inicial (imutável), cronograma vigente, **folgas e caminho crítico** calculados em código.
- Responsável por atividade e quantidade total (opcionais).
- **Conversa com o agente** (texto e fotos): a IA interpreta e propõe, você confirma no painel "O que entendi".
- RDO com todas as seções, revisão manual, alteração pontual por IA, envio para aprovação, aprovação/devolução,
  **bloqueio** do RDO aprovado e **PDF** (fotos no final).
- **Tendência**: só muda com impacto confirmado, calculado pela lógica do cronograma (não soma dias às cegas).
- Tela de acompanhamento: avanço planejado × realizado, desvio, impactos (informado × calculado) e limitações.

## Regras do produto que o código garante (e os testes verificam)

- A IA nunca altera baseline nem cronograma vigente; nada é gravado sem sua confirmação.
- Atividade que a IA não encontra ou em dúvida: você escolhe; nunca é gravada por suposição.
- Concluir (100%) sempre pede confirmação. Quantidade sem quantidade total **não** vira percentual.
- Avanço abaixo do planejado **não** muda a tendência. Impacto de 3 dias numa atividade com folga pode dar 0.
- Atividade sem relações: folga "não calculada" (o sistema não inventa relações).
- Só RDOs **aprovados** alimentam avanço realizado, impactos e indicadores. Aprovado é imutável (no código e no banco).
- Baseline é imutável (também no banco).

## O que ficou de fora do MVP (continua no escopo, segunda etapa)

Assinaturas/cobrança e painel do proprietário, multiempresa e demais perfis, MS Project e Primavera,
Gantt interativo e várias baselines, áudio, clima automático, RDO retificador, exportação em Excel e em lote,
otimização de fotos, dashboards, riscos, pendências e produtividade, notificações e auditoria, LGPD.

## Decisões que tomei (confirme ou corrija)

1. Neste MVP só existe a relação término-início (FS) sem defasagem. Outros tipos/defasagens são aceitos com **aviso** na prévia.
2. Durações e desvios são em **dias úteis** (segunda a sexta). Atividades sem predecessoras começam na data do arquivo.
3. Avanço realizado = média ponderada pela duração das atividades; atividade sem medição conta como 0% (e é sinalizada).
4. Impacto "atraso/antecipação" é informado em dias úteis. Antecipação só reduz o prazo se a lógica do cronograma permitir.
5. Clima é informado manualmente (clima automático é segunda etapa).
6. Data padrão do RDO é o dia útil anterior; retroativo limitado a 30 dias (fixo no código por enquanto).
7. Com um único projeto de teste, os dois usuários têm todos os perfis (planejador, responsável pelo RDO, aprovador).
   Nada impede que o mesmo usuário preencha e aprove, o que é aceitável só no teste.

## Estrutura

```
app/       telas do Streamlit (main.py é a entrada)
core/      regras de planejamento, SEM IA: calendário, CPM, importação, avanço, tendência
ai/        único ponto de contato com a IA (provider.py), instruções e validação do que a IA devolve
data/      contrato de dados + versão em memória (testes) + Supabase
services/  fluxo do RDO: rascunho, aprovação, consolidação
reports/   PDF e resumo do cronograma
tests/     testes automáticos
exemplos/  cronograma-teste.xlsx e 20 relatos fictícios para medir o agente
schema.sql estrutura do banco (rodar uma vez no Supabase)
```

## Como rodar os testes (não precisa de internet nem de contas)

```
pip install -r requirements.txt
python -m pytest -q
```

## Versão demo (abre sem login, sem Supabase e sem Gemini)

```
streamlit run app/demo.py
```

Já vem com um projeto fictício, um cronograma importado e um RDO aprovado, para as telas não começarem vazias.
A IA é **simulada** por palavras-chave (`ai/demo_provider.py`): entende relatos curtos como "instalamos 30 metros de
tubulação e tivemos atraso na entrega das conexões", mas não é a IA de verdade. Os dados ficam na memória e
somem quando o app reinicia; quem abrir o link vê os mesmos dados. Serve para mostrar o produto, não para trabalhar.

## Como outra pessoa abre (sem saber de programação)

O app é uma página web. Quem for usar só precisa de um **link** e de um navegador (celular, tablet ou PC):
não instala nada. O link vem de publicar o repositório no **Streamlit Community Cloud** (gratuito):

1. Com o código no GitHub, entre em share.streamlit.io com a conta do GitHub e clique em *Create app*.
2. Escolha o repositório, a branch `main` e o arquivo de entrada:
   - `app/demo.py` para a **demo** (não precisa de nenhum segredo);
   - `app/main.py` para o **MVP real** (precisa dos segredos de *Settings > Secrets*, ver abaixo).
3. O Streamlit gera um endereço (algo como `nome-do-app.streamlit.app`). Mande esse link ao seu amigo.
4. No MVP real, ele entra com o e-mail e a senha que você criou para ele no Supabase.

## Como colocar para funcionar (ordem)

1. **Supabase** (supabase.com): crie um projeto. Em *SQL Editor*, cole o conteúdo de `schema.sql` e rode **uma vez**.
2. **Usuários**: *Authentication > Users > Add user*: crie você e seu amigo (e-mail e senha).
3. **Empresa e perfis**: no fim do `schema.sql` há um bloco de exemplo comentado. Troque os e-mails e rode.
4. Se ao entrar aparecer "usuário não vinculado a uma empresa", o passo 3 não foi feito para aquele e-mail.
5. **Gemini**: crie uma chave em aistudio.google.com. Na camada gratuita o conteúdo enviado pode ser usado pelo Google,
   então **use só dados fictícios** (como os de `exemplos/`).
6. **Segredos**: copie `.streamlit/secrets.toml.example` para `.streamlit/secrets.toml` e preencha.
   Use a chave **anon** do Supabase, nunca a `service_role`. O `secrets.toml` já está no `.gitignore`.
7. Rodar local: `streamlit run app/main.py`. Para publicar: Streamlit Community Cloud, apontando para este repositório
   e `app/main.py`, com os mesmos segredos em *Settings > Secrets*.

## Primeiro teste sugerido

1. Crie um projeto e importe `exemplos/cronograma-teste.xlsx`. Confira na prévia o aviso da A30 (sem relações).
2. Em *Projeto e cronograma*, defina a quantidade total e a unidade de uma atividade, se quiser testar % por quantidade.
3. Em *Conversa do dia*, use os relatos de `exemplos/relatos-teste.md`. Anote acertos de atividade e perguntas desnecessárias.
4. Revise em *RDOs*, envie para aprovação, aprove, baixe o PDF e veja o *Acompanhamento*.

## Limitações conhecidas

- O Streamlit não funciona offline e precisa de internet no canteiro.
- O nome do modelo Gemini (`GEMINI_MODEL`) e os limites da camada gratuita mudam: confira no Google AI Studio.
- O projeto gratuito do Supabase pode ser pausado após um período sem uso: confira a regra vigente.
- `requirements.txt` não fixa versões. Quando tudo funcionar, fixe-as (`pip freeze`) para não quebrar com atualizações.
- Sem controle de uso da IA por assinatura (vem com o módulo de assinaturas).
