# PROMPT — alinhar a entrada no Mercado Livre com o pedido mínimo de R$ 3.000

Cole no Cursor dentro de `Robo-Markplaces`, na branch `feature/atualizacao-robo`.

Não crie outra branch. Não mude de branch. O trabalho começa aqui e alinha o repositório a este cenário. Se o arquivo atual não bater com o trecho citado, pare e mostre o trecho real antes de editar.

Esta branch nasce de `main` em `ba991bf` (merge do PR #354). O push local anterior desta branch não chegou ao GitHub: o PDF `novos.xls/Catálogo Digital Completo.pdf` tem 169 MB e o GitHub recusa arquivo acima de 100 MB. Não reintroduza esse PDF. Não use `--force` para cobrir o histórico local que contém esse arquivo.

---

## CONTEXTO

CNPJ da frente Impala: `52.668.583/0001-27`, seller Mercado Livre `1651424153`, CNAE `4772-5/00`.

O fornecedor exige pedido mínimo de R$ 3.000. A unidade de venda do esmalte regular na tabela `planilhas_ecommerce/planinhas/TABELA  MUNDIAL-IMPALA 2026.xlsx` é a CX6 a R$ 17,22 líquidos (6 × R$ 2,87, desconto 49,9%). O fardo de 240 frascos não melhora o desconto.

O ponto de ruptura (`integracoes/empresa/ponto_ruptura_segundo_cnpj.py`) só libera com os dois kits ao mesmo tempo:

- `IMP-MIMO-003` e `IMP-PERL-004` com MLB preenchido
- estoque ≥ 30 em cada um (`PONTO_RUPTURA_ESTOQUE_MIN`)
- anúncio Impala ativo
- pelo menos 1 pedido nosso
- 20 avaliações no anúncio da frente e nota ≥ 4,8
- leitura de Ads visível com ACOS ≤ 20%
- menos de 2 reclamações
- reputação sem laranja/vermelho, atraso e cancelamento abaixo de 5%

Dez avaliações deixam o veredito em `aproximando`. Vinte, com o resto verde, deixam `liberado`.

Hoje o briefing está `ainda_nao`: zero anúncios Impala no ar, zero avaliações, MLB `MLB_PREENCHER`, estoque zero. A busca de concorrente segue cega (HTTP 403). Comprar estoque não abre essa amostra.

Leitura de venda que existe (abril/2026, `planilhas_ecommerce/Cruzamento_Kits_ML_Tabela_Impala.xlsx` e `catalogo/produtos.json`):

- Perolado, Sonho / Polar / Lua / Dengo: kit com +5.000 vendas e 15 por dia, preço de mercado R$ 42,00.
- Mimo, Admire / Sutileza / Amor Profundo: kit marcado `VALIDACAO`, zero por dia. Não tem venda própria medida.
- Ju Paes, POV e Bailarina não entram neste pedido.

Lucro por kit já gravado, taxa Mercado Livre 18%, antes do Simples:

- Perolado R$ 39,90: entram R$ 32,72. Esmalte R$ 11,48, embalagem e caixa R$ 3,75, frete estimado R$ 11,00. Lucro R$ 6,49. Piso de 15% em R$ 39,15.
- Mimo R$ 44,90: entram R$ 36,82. Esmalte R$ 8,61, Carmed R$ 7,00, embalagem R$ 3,52, frete estimado R$ 9,00. Lucro R$ 8,69. Piso de 15% em R$ 41,99.

O Simples ainda sai desse lucro. Não trate R$ 6,49 como dinheiro livre.

---

## CENÁRIO QUE ESTA BRANCH PASSA A SEGUIR

Pedido único de 174 caixas, R$ 2.996,28:

- Mimo: 6 caixas de cada cor (36 kits). Mantém 30 no anúncio e ainda admite 6 saídas sem cair do estoque mínimo.
- Perolado: 39 caixas de cada cor (234 kits). O anúncio mostra 30. O depósito repõe.

No dia em que a conta puder publicar, os dois anúncios sobem juntos. Mimo a R$ 44,90. Perolado a R$ 39,90. Estoque visível 30 em cada. Os pedidos são conduzidos ao Perolado. O Mimo fica no ar para o checklist ver MLB e estoque. Não empurrar o Mimo: as 36 unidades são o colchão do estoque 30.

Ads pago fica em zero até 20 avaliações e nota 4,8. A leitura do gatilho precisa existir mesmo com a decisão de não gastar. Depois disso o teto é R$ 10 por dia, e ACOS acima de 20% desliga.

Montar agora só o que vai para o anúncio (30 + 30). O restante permanece na CX6. Carmed só na quantidade dos anúncios de Mimo, teto R$ 7,00 por unidade.

---

## GARANTIA

Isto alinha catálogo, doutrina e um plano de pedido. Não publica anúncio. Não liga Ads. Não chama a API do Mercado Livre. Não grava token. Não baixa preço abaixo do piso. Não inventa `sold_quantity`, frete real, alíquota do Simples nem prazo do fornecedor: onde o dado não existe, o campo fica explícito como estimativa ou pendência.

---

## PASSOS

1. **`catalogo/pedido_minimo_impala_3000.json`** (criar)
   - Versão, data de referência `2026-12-04`, fonte da tabela 2026, valor do pedido, preço da CX6.
   - Duas linhas de compra, com cor, caixas, frascos, kits montáveis e valor.
   - Preço, piso, frete estimado, lucro e papel de cada kit (`perl` gira pedido, `mimo` segura o estoque 30).
   - Gates da ruptura copiados dos nomes já usados no código: `avaliacoes` 20, `nota` 4.8, `estoque` 30 nos dois SKUs, `acos_max` 0.2, `claims` < 2.
   - Lista do que este pedido não compra: Ju Paes, POV, Top Coat Pro Finish, Bailarina, kit 10, kit 15, kit 30, aba Mundial.
   - Pendências sem número inventado: frete cotado, alíquota do Simples, prazo de pagamento, `sold_quantity` ao vivo.

2. **`catalogo/doutrina_guerra_impala.json`**
   - Manter piso 15%, taxa 0,18, preços de fase e os `nao_fazer_global`.
   - No fase 0 e fase 1, o texto passa a dizer que MIMO e PERL sobem no mesmo dia, estoque visível 30, reposição do Perolado pelo depósito, Mimo sem empurrão de volume.
   - `estoque_validacao` deixa de ser a meta da ruptura. A meta de estoque no ar é 30 nos dois. O depósito guarda o restante da nota.
   - Não apagar `estoque_ideal` 60 nem os gatilhos de Ads.

3. **`catalogo/produtos.json`**
   - Só `IMP-MIMO-003` e `IMP-PERL-004`.
   - Registrar em campo novo, sem mexer em `preco`, `custo_*` nem `frete_estimado`, a quantidade comprada e a quantidade visível: Mimo 36 comprados / 30 no ar; Perolado 234 comprados / 30 no ar.
   - `estoque_total` e `canais.mercadolivre.estoque` continuam 0 até existir MLB e estoque físico confirmado.
   - `item_id` continua `MLB_PREENCHER`.

4. **Teste**
   - Acrescentar em teste já existente da doutrina, ou num teste novo pequeno, a leitura do JSON do pedido: 174 caixas, soma R$ 2.996,28, só os dois SKUs, estoque visível 30, preços iguais aos pisos já gravados (Mimo ≥ 41,99, Perolado ≥ 39,15).
   - Rodar `ruff check` nos arquivos mexidos e o teste novo. A suíte inteira precisa continuar passando.

5. **Não fazer**
   - Não recalcular margem com Simples chute.
   - Não trocar o frete estimado de R$ 11,00 e R$ 9,00 por outro número sem cotação no repositório.
   - Não publicar Ju Paes na fase 0.
   - Não ligar Product Ads.
   - Não versionar PDF acima de 100 MB nem a pasta `novos.xls/`.

---

## PRONTO QUANDO

- `feature/atualizacao-robo` contém o JSON do pedido e a doutrina descreve os dois anúncios no mesmo dia.
- Os preços e os custos dos dois kits permanecem os que já estavam em `produtos.json`.
- O teste do pedido passa e o `ruff` dos arquivos alterados passa.
- O veredito de ruptura continua `ainda_nao` enquanto não houver MLB, estoque real e avaliação. Este prompt não finge que a ruptura já liberou.
