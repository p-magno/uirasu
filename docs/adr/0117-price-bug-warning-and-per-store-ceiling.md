# 0117. Price Bug Warning Wording, 90% Threshold, and a Store Ceiling for Expensive Products

- **Date:** 2026-12-29
- **Status:** Accepted
- **Amends:** ADR 0005 (Possible Price Bug triggers and alert wording)
- **Relates to:** ADR 0001, ADR 0025, ADR 0030, ADR 0032

## Context

ADR 0005 classifies an **Offer** as a **Possible Price Bug** from an extreme discount against a
reference price or from explicit pricing-error signals in the text, excludes it from the historical
baseline, and attaches a cancellation-risk warning. ADR 0005 names two references, the historical
median and a **Curated Item**'s expected resale price; the engine passes only the second to this
classification. A drop below the median is read by the anomaly detector and by the price drop of
ADR 0069, and neither adds this warning.

Some pricing mistakes arrive with neither: no reference price, and no word such as "bug" in the
title. Holding those posts would hide a real opportunity when the store honors the price, and
publishing them without a warning leaves readers unaware that the order may be cancelled.

Saved posts from 2026-10-30 to 2026-12-29 (61 days) were replayed through the engine. Two hardware
retailers had 10,486 Offers, 7 of them at R$ 5.00 or less: a case, a water cooler, a processor, a
power supply, a monitor, a motherboard and a kit of five fans. The price was implausible for each
product; whether a store honored any of them is unknown. The same stores also sell mice, mouse pads,
single fans and thermal paste, and the cheapest one in the period cost R$ 5.99, so a price ceiling
alone would soon warn about something that really costs that little.

## Decision

1. **Publish with a warning instead of holding posts.** No **Offer** is held, delayed or dropped as a
   pricing error.
2. **The extreme-discount threshold goes from 60% to 90% below the reference price**
   (`extreme_discount_percent` in `config/examples/classification.toml`): 89.9% stays a
   **Promotion**, 90.0% is a **Possible Price Bug**.
3. **`pt-BR` wording:** `"Possível bug de preço: a loja pode cancelar o pedido e devolver o valor."`
   It never states that the price is a mistake and never promises a refund.
4. **A new optional trigger, from two keys of `[price_bug]`:**
   - `store_max_price`: a price ceiling per store id, inclusive, as a string (ADR 0025). It is an
     amount in the currency of the **Offer**, which is the one of its **Market**: BRL in BR. There is
     no key for the currency, so a configuration reused in another **Market** needs its own ceilings;
   - `expensive_product_types`: the kinds of product the ceilings apply to.

   An **Offer** is a **Possible Price Bug** when its store has a ceiling, its price is at or below it,
   and its title **starts** with one of the types: whole words, accents and case ignored. The store is
   the retailer of the **Canonical URL**, never the one a **Source** names, and with a link of no
   recognized retailer the trigger is off. No reference price is needed. "Suporte de
   Placa de Vídeo", "Cooler para Gabinete" and "Cabo para Monitor" do not start with a type. A kit is
   a type like any other: with "kit fan" and "kit ventoinhas" listed, "Kit Fan com 3" is flagged,
   while "Kit Teclado e Mouse" and a single fan are not.
5. **Off by default, and nothing about a store in the code.** Without the two keys, and with the same
   `extreme_discount_percent` and `signals`, the classification does not change; the wording of
   decision 3 does, in every alert that carries the warning. Store ids, ceilings and types exist only
   in the configuration (ADR 0001).
6. **A ceiling without types is a configuration error; types without a ceiling do nothing.** Alone, a
   ceiling could only warn about cheap accessories, which is what decision 4 avoids, or be ignored in
   silence. As with any inconsistent configuration (ADR 0025), loading stops and the error names the
   key. Removing `store_max_price` turns the trigger off.

**User rationale:** The owner decided on 2026-12-29 to publish with a warning rather than hold the
post, since readers can be told that the order may be cancelled and refunded, and to use 90%, a discount
the owner called considerable. On 2026-12-30 the owner approved the wording, the R$ 5.00 ceiling for
the two retailers, and the limit to expensive products, choosing among the options below, with no
further reason. Decision 6 is a detail of the implementation, reviewed with the pull request.

## Considered Options

- **Ceiling and product type at the start of the name (chosen):** the same 7 posts as the ceiling
  alone. An accessory stays out as long as its name starts with another word. A product described in
  an unusual way is missed.
- **Ceiling alone:** simplest, with the same result in the measured period, but the first mouse pad at
  R$ 5.00 gets a false warning.
- **Ceiling and a list of excluded accessories:** the list never ends, and excluding every fan loses
  the kit of five.
- **The type anywhere in the name:** flags the bracket of a video card and the cooler of a case.
- **One global ceiling for every store:** general and marketplace stores have many genuine Offers
  below R$ 5.00.
- **Hold or drop low-price posts before the engine:** readers never see a mistake, and also never see
  a price the store honors.

## Consequences

- A flagged **Offer** gets every effect of a **Possible Price Bug**: both warning lines in its alert
  (cancellation, and resell only after the product arrives; a watch alert shows only the first), a
  price that is recorded but left out of the baseline, no automatic purchase, and a place in
  great-deals-only channels (ADR 0030).
- In the replayed period the trigger added 4 messages to the general channel, all of them between
  2026-11-27 and 2026-11-30, and a fifth on 2026-10-30 if the store of one shortened link is
  confirmed. No message disappeared, and no later message changed because of the prices left out of
  the baseline.
- **Known limit: only the start of the name is read.** An accessory named after the type, such as
  "Monitor suporte" or "SSD case", gets the warning at or below the ceiling. Of the 10,486 Offers of
  the two retailers, 6,299 start with one of the approved types and none of them is an accessory, at
  any price: the two retailers put the word of the accessory first. Above the ceiling, the cheapest
  of those names is a kit of three fans at R$ 29.00. There is no list of excluded words.
- A link of no recognized retailer never gets this warning, whatever store the **Source** names. A
  shortened link has to be resolved before its **Offer** reaches the engine.
- The types have to be written as the stores write them. A promotional word before the name ("Voltou!
  Placa de Vídeo") keeps the trigger out: 6 of the 10,486 Offers, all at normal prices.
- Changing a ceiling, a store or a type, or turning the trigger off, is an edit in
  `classification.toml`. Messages already sent and prices already left out of the baseline stay as
  they are.
