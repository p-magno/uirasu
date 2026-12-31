# 0117. Price Bug Warning Wording, 90% Threshold, a Store Ceiling for Expensive Products, and the Price Mark

- **Date:** 2026-12-29, completed on 2026-12-30
- **Status:** Accepted
- **Amends:** ADR 0005 (Possible Price Bug triggers and alert wording), ADR 0112 (options with a warning)
- **Relates to:** ADR 0001, ADR 0004, ADR 0025, ADR 0030, ADR 0032, ADR 0069, ADR 0118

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

Two things were found after the first version of this record:

- **The mistake may be in the post, not in the store.** Five of the seven prices came from one
  channel within 40 minutes, written "1,40" or "1,95" for products that the same channel sells for
  more than a thousand reais, or probably does. That looks like thousands written short, so a reader
  may open the link and see the ordinary price. A warning that only speaks of a cancelled order does
  not describe that.
- **The classification is also a routing key.** With the ceiling classifying the Offer as a Possible
  Price Bug, 1,500 random sets of Routing Rules were compared with and without it: in 756 of them the
  Offer stopped reaching a Destination, and in 972 when the product had a price history. A channel
  whose rules only name `promotion` never got the post, which is what decision 1 forbids.

## Decision

1. **Publish with a warning instead of holding posts.** No **Offer** is held, delayed or dropped as a
   pricing error.
2. **The extreme-discount threshold goes from 60% to 90% below the reference price**
   (`extreme_discount_percent` in `config/examples/classification.toml`): 89.9% stays a
   **Promotion**, 90.0% is a **Possible Price Bug**.
3. **One `pt-BR` wording for every warning of a possible bug**, whatever triggered it:
   `"Possível bug de preço: pode ser erro do anúncio, ou a loja pode cancelar e devolver o valor.
   Confira no site."` It never states that the price is a mistake and never promises a refund.
4. **A new optional trigger, from two keys of `[price_bug]`:**
   - `store_max_price`: a price ceiling per store id, inclusive, as a string (ADR 0025). It is an
     amount in the currency of the **Offer**, which is the one of its **Market**: BRL in BR. There is
     no key for the currency, so a configuration reused in another **Market** needs its own ceilings;
   - `expensive_product_types`: the kinds of product the ceilings apply to.

   An **Offer** gets the **Price Mark** of decision 5 when its store has a ceiling, its price is at or
   below it, and its title **starts** with one of the types: whole words, accents and case ignored.
   The store is the retailer of the **Canonical URL**, never the one a **Source** names, and with a
   link of no recognized retailer the trigger is off. No reference price is needed. "Suporte de
   Placa de Vídeo", "Cooler para Gabinete" and "Cabo para Monitor" do not start with a type. A kit is
   a type like any other: with "kit fan" and "kit ventoinhas" listed, "Kit Fan com 3" is marked,
   while "Kit Teclado e Mouse" and a single fan are not.
5. **What the price alone says is a Price Mark, one line and nothing more.** The Offer stays a
   **Promotion**. Its alerts carry the warning of decision 3, once, however many triggers found it. It
   goes to the same **Destinations**; the mark alone does not make it a **Great Deal**; the alert has
   no "resell only after it arrives" line of its own; and the resale radar still looks at it
   (ADR 0004). Two effects of a Possible Price Bug remain, because they are about the price: it is
   recorded and left out of the baseline, and it is never bought automatically (ADR 0017).

   A signal word in the text, and a price 90% below the reference of a Curated Item, still make a
   Possible Price Bug, with every effect of ADR 0005 and the new wording.
6. **Off by default, and nothing about a store in the code.** Without the optional keys, and with the
   same `extreme_discount_percent` and `signals`, the classification and the routes do not change; the
   wording of decision 3 does, in every alert that carries the warning. Store ids, ceilings and types
   exist only in the configuration (ADR 0001).
7. **A ceiling without types is a configuration error; types without a ceiling do nothing.** Alone, a
   ceiling could only warn about cheap accessories, which is what decision 4 avoids, or be ignored in
   silence. As with any inconsistent configuration (ADR 0025), loading stops and the error names the
   key. Removing `store_max_price` turns the trigger off.

**User rationale:** The owner decided on 2026-12-29 to publish with a warning rather than hold the
post, since readers can be told that the order may be cancelled and refunded, and to use 90%, a discount
the owner called considerable. On 2026-12-30 the owner approved the R$ 5.00 ceiling for the two
retailers and the limit to expensive products, and, after the two findings above, the wording of
decision 3 and the mark of decision 5, choosing among the options below with no further reason.
Decision 7 is a detail of the implementation, reviewed with the pull request.

## Considered Options

**Which cheap prices get the warning**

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

**What the warning does to the Offer**

- **A mark that adds one line (chosen):** no set of the 1,500 random rules lost or gained a
  Destination, with or without a price history.
- **Change the classification to Possible Price Bug (the first version of this record):** no new field,
  but it loses the channels above unless every configuration repeats its `promotion` rules, and it
  puts what may be a typing mistake in the general channel.
- **The mark, with the radar turned off for a marked Offer:** the owner's own resale alert disappears in
  519 of the 1,500 when the product has a history.
- **The mark also for a Curated Item 90% below its reference:** one rule for every price, but it changes
  what is already published today, in 586 of the 1,500.

## Consequences

- In the replayed period the ceiling changes 9 messages, by one line each, and no message is added,
  removed or sent elsewhere. Seven prices are left out of the baseline, and no later message changed
  because of that.
- **Known limit: the next post of the same product may stop being a Great Deal.** What decision 5
  keeps is the route of the marked Offer. Its price is not a sample of the baseline, so a product with
  few earlier prices may be one short on the next post, and the price drop of ADR 0069 abstains. That
  post then goes only where an ordinary Promotion goes, and to no channel at all when the only rules
  for it have `great_deals_only`. Counting the marked price instead would put in the baseline what
  ADR 0005 keeps out of it.
- `possible_price_bug` rules in `routing.toml` match only the word signal and the Curated Item
  reference. A reader who wants every warned Offer apart has no rule for it.
- The page of an old **Tracked Link** (ADR 0112) lists similar **Promotions** with no room for a
  warning. An Offer whose published message carries any warning is now left out of that list; before,
  only a Possible Price Bug was. That also leaves out an Offer whose only warning is that it was seen
  hours ago.
- **Known limit: only the start of the name is read.** An accessory named after the type, such as
  "Monitor suporte" or "SSD case", gets the warning at or below the ceiling. Of the 10,486 Offers of
  the two retailers, 6,299 start with one of the approved types and none of them is an accessory, at
  any price: the two retailers put the word of the accessory first. Above the ceiling, the cheapest
  of those names is a kit of three fans at R$ 29.00. There is no list of excluded words.
- **Known limit: a caption with a very long name full of emoji.** Telegram takes 1,024 UTF-16 units
  under a photo. With the longest title and coupon an Offer accepts (300 characters each), the message
  with this warning needs fewer, about 800. An emoji counts as two units: a title of 300 characters with
  more than about 200 emoji passes the limit when the coupon is as long, in letters or in emoji, and
  then what a **Publisher** does with the excess decides whether the end of the warning is seen. With a
  coupon of ordinary length it fits. A message without a photo has room for all of it.
- A link of no recognized retailer never gets the mark of the ceiling, whatever store the **Source**
  names. A shortened link has to be resolved before its **Offer** reaches the engine.
- The types have to be written as the stores write them. A promotional word before the name ("Voltou!
  Placa de Vídeo") keeps the trigger out: 6 of the 10,486 Offers, all at normal prices.
- Changing a ceiling, a store or a type, or turning the trigger off, is an edit in
  `classification.toml`. Messages already sent and prices already left out of the baseline stay as
  they are.
