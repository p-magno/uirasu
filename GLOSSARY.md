# Uirasu

Uirasu is a multi-market deal intelligence, resale radar, and publication engine that ingests offers from permitted sources, evaluates pricing and seller trust, and routes alerts to personal or public destinations.

## Language

### Ingestion & Catalog

**Offer**:
A time-bound commercial opportunity for a **Product** at a stated **Money** price (with optional coupon or payment conditions) observed from a **Source** at a specific time.
_Avoid_: Post, deal message, listing, promo

**Perk**:
A benefit that is not the purchase of a **Product**: a free game, a free or discounted subscription or trial, or an app promotion such as a delivery-app coupon. It is published alongside **Offers** but is not one, because it has no Product price.
_Avoid_: Freebie, giveaway, opportunity

**Source**:
An external origin that supplies **Offers** into the system, such as an official retail API, an official store channel, a public feed, or a monitored deal channel.
_Avoid_: Feed, scraper, channel, input

**Product**:
A distinct commercial good sold by one or more retailers across a **Market**.
_Avoid_: Item, SKU, goods

**Product Key**:
The canonical identity used to recognize that two **Offers** refer to the same **Product**, resolved first from a retailer's native identifier and falling back to a normalized title signature.
_Avoid_: Product ID, fingerprint, hash

**Discovered Product**:
A **Product** first observed through a **Source** that is not yet a **Curated Item**, tracked automatically so its price history can support future anomaly detection and curation.
_Avoid_: Unknown item, untracked product

**Curated Item**:
A **Product** explicitly selected for active resale tracking, paired with an expected resale value, marketplace fees, and minimum target **Net Margin**.
_Avoid_: Watchlist entry, favorite, target product

**Money**:
A monetary amount paired with an explicit currency code so prices and **Net Margin** calculations remain unambiguous across **Markets**.
_Avoid_: Price, value, BRL

**Market**:
A commercial region defined by country, primary currency, and language locale in which **Offers** are priced, normalized, and routed to matching **Destinations**.
_Avoid_: Country, region, locale

### Classification & Pricing

**Promotion**:
A legitimate discounted **Offer** whose price reflects an intentional retailer sale, coupon, or payment discount rather than a system pricing mistake.
_Avoid_: Normal deal, discount, sale

**Possible Price Bug**:
An **Offer** exhibiting an extreme price drop relative to reference pricing or carrying an explicit pricing-error signal; it carries cancellation risk and is excluded from historical baseline calculations.
_Avoid_: Glitch, error fare, promobug, mistake

**Price Mark**:
What a **Promotion** gets when its price alone looks like a mistake of the post or of the store: at or below the ceiling of its store for an expensive kind of product (ADR 0117), or far below its **Usual Price** (ADR 0118). It adds the warning of a **Possible Price Bug** to the alerts, keeps the price out of the baseline and vetoes an automatic purchase, and never changes the **Destinations**.
_Avoid_: Bug flag, suspicious offer, price alert

**Usual Price**:
The median of the earlier prices of the same product at the same store, when they are recent, enough and close to one another. Only an **Offer** whose **Source** says that its price can be compared is measured against it (ADR 0118).
_Avoid_: Normal price, list price, "from" price

**Net Margin**:
The expected resale profit of an **Offer** after deducting purchase price, shipping, and resale marketplace fees from the expected resale price, expressed as both an amount in **Money** and a percentage.
_Avoid_: Profit, spread, markup

**Resale Opportunity**:
An **Offer** flagged for personal purchase and later physical resale because it either beats a **Curated Item**'s minimum **Net Margin** or triggers a historical price anomaly.
_Avoid_: Flip, arbitrage alert, buy signal

**Seller Reliability**:
A three-level trust classification (`verified`, `caution`, or `unreported`) assigned to an **Offer**'s merchant based on store identity or structured seller metrics when the **Source** provides them.
_Avoid_: Store score, merchant rating, trust level

**Niche**:
A topical vertical (such as hardware, fashion, or sports) assigned to an **Offer** to filter relevance and determine which **Destinations** receive it.
_Avoid_: Category, tag, vertical, topic

**Suggested Niche**:
The **Niche** a **Source** proposes for one of its Offers, used only when no Niche rule matches the title and only if the taxonomy has it.
_Avoid_: Default category, fallback tag, source niche

### Links & Compliance

**Canonical URL**:
The clean, resolved retailer address of a **Product** stripped of link shorteners, campaign parameters, and third-party affiliate tags.
_Avoid_: Clean link, raw URL, final URL

**Affiliate Link**:
A monetized URL generated from a **Canonical URL** by an **Affiliator** for third-party **Destinations**, never used for personal resale purchases.
_Avoid_: Tracking link, monetized URL, promo link

**Affiliator**:
A domain boundary responsible for transforming a **Canonical URL** into an **Affiliate Link** according to an affiliate program's rules.
_Avoid_: Link converter, tagger, link rewriter

**Attribution Tag**:
The label inside an **Affiliate Link** that names the **Destination** it was published to, so a program's reports split clicks and commission per Destination.
_Avoid_: Sub-ID, tracking ID, UTM (those are each program's name for it)

### Routing & Publication

**Destination**:
A target audience endpoint (such as a personal resale channel or a niche-specific public channel) classified by ownership as either personal use or third-party audience.
_Avoid_: Channel, chat, output, group

**Routing Rule**:
A policy mapping an **Offer**'s **Market**, **Niche**, and classification (**Promotion**, **Possible Price Bug**, or **Resale Opportunity**) to one or more **Destinations**.
_Avoid_: Dispatch rule, channel mapping

**Watch Rule**:
A keyword-based alert policy (required whole words/phrases, optional exclusions, optional maximum **Money** price, **Niche**, and retailer filters) that sends a dedicated watch alert to configured **Destinations** whenever an **Offer** matches, independent of **Curated Item** resale tracking.
_Avoid_: Saved search, filter, resale item

**Subscriber Watch**:
A **Watch Rule**'s matching criteria owned by one subscriber, who is its only recipient: it names no **Destination**, cannot reach an editorial channel or another subscriber, and can be created, edited, paused, resumed and deleted only by its owner. It is kept apart from editorial configuration and survives restarts.
_Avoid_: Subscription, personal channel, user rule

**Unchecked Post**:
A post whose store link the **Source** was not allowed to open, so only its name and price are known. It may alert the owners of matching **Subscriber Watches** and reaches nothing else: no other **Destination**, no price history, no language model.
_Avoid_: Unverified offer, offer without a link

**Subscriber**:
A person who joined the free pilot with the invite code from a private chat with the bot. Their random owner id owns their **Subscriber Watches**; their Telegram id is kept only in the subscriber table. A subscriber who stopped (`/parar`) or blocked the bot gets no alert, and their watches stay.
_Avoid_: User, member, follower

**Watch Template**:
The owner's own wording for the alert line of a **Subscriber Watch**, filled only with allow-listed facts of the matching **Offer** (product, price, store) and the watch's price ceiling. It changes what the alert says, never who receives it; without one, the alert keeps the default line.
_Avoid_: Message script, custom format, macro

**Single-Channel Store**:
A store whose affiliate rules forbid the same **Offer** in two channels for the same audience, so each of its **Offers** reaches one third-party **Destination** only: a **Great Deal** the general channel, any other **Offer** its niche channel.
_Avoid_: Exclusive store, one-channel shop

**Great Deal**:
An **Offer** good enough for a great-deals-only **Routing Rule** (such as the one feeding a general channel): its price is at or below a target price the owner lists for the product, it is a **Possible Price Bug**, its price is clearly below the median of the same product's earlier prices (the price drop, ADR 0069), or its source post receives enough purchase comments within minutes (the community signal, optional).
_Avoid_: Top deal, hot deal, best offer

**Storefront**:
The public web page listing the current **Offers** published for third parties, plus a link-in-bio page for social profiles.
_Avoid_: Site, shop, landing page, vitrine

**Tracked Link**:
A short link of the owner's that records each click (which **Destination**, which **Offer**, when) before sending the visitor to the **Affiliate Link**.
_Avoid_: Short URL, redirect, cloaked link

**Offer Score**:
A 0–100 rating of how worth publishing an **Offer** is, with a breakdown per criterion; it orders the **Storefront** and picks Offers for limited outlets.
_Avoid_: Rank, rating, deal score

**Offer Card**:
An image made by the engine for an **Offer** or a **Coupon**: the price or the discount and the owner's brand, with the program's official product image when it may be used.
_Avoid_: Banner, thumbnail, watermark

**Source Provenance**:
Where a **Source**'s Offers really come from: whether it posts first or repeats another Source, how many seconds later, and which upstream feeds it.
_Avoid_: Source quality, reliability

**Publisher**:
A domain boundary responsible for delivering an **Offer** to a **Destination** and updating a previously delivered message in place.
_Avoid_: Forwarder, sender, poster

**Two-Phase Publication**:
A delivery pattern in which a **Publisher** immediately dispatches an **Offer** with deterministic essentials (link, price, coupon, **Niche**, **Seller Reliability**, and risk or resale alert) and asynchronously edits the published message once slower enrichment completes.
_Avoid_: Delayed post, async edit

**Offer Outbox**:
The versioned JSON Lines file through which uirasu hands routed **Offers** to the owner's video project; the video project only reads it.
_Avoid_: Queue, feed, export

**Coupon**:
A store's discount code announced in a post: the store, the code, the discount (an amount or a percentage with an optional cap), the minimum purchase and, when written, its validity. It is published with its facts only, once per validity (a day when none is written), and edited to ended when the source says so or the validity passes.
_Avoid_: Voucher, promo code post

**Coupon Page**:
The store's own page where its coupons are claimed, linked without affiliate; a store without one gets its Coupons published with the code alone.

**Post Text**:
The text of a post that did not become an Offer, as a Source delivers it; its links never reach the engine.

### Purchasing

**Purchaser**:
A domain boundary that turns an approved **Resale Opportunity** into a purchase through one official channel, such as a one-tap alert to the owner, an official order channel, or an official agent payment credential.
_Avoid_: Buyer bot, checkout bot, auto-buyer

**Purchase Policy**:
The set of structured rules (minimum **Net Margin**, spending caps, allowed retailers, **Seller Reliability**, no **Possible Price Bug**, no repeat **Product Key**) that alone decides whether a **Resale Opportunity** may be bought.
_Avoid_: Buy rules, buying criteria, AI decision

**Shadow Purchase**:
A purchase the **Purchase Policy** would have made, recorded without spending money so the radar's hit rate can be measured against later prices.
_Avoid_: Simulated purchase, paper trade, dry run
