# How exact the numbers are

The rates come from real quotes on JLCPCB's and JLC3DP's order forms. The quotes are in the project's
[`observations/`](https://github.com/kovalev-org/jlc-quoter/tree/patched/observations) folder, and the tests price every one of
them again. `jlcq check` shows the comparison number by number, [in a copy of the repository](observations.md#a-recorded-quote).

**Prices change.** The dates below say when the quotes were read. If the form shows something else today, the form is
right: [tell us](observations.md).

## 3D printed parts

Read on 2026-12-24 and 2026-12-25 without signing in, on shapes generated for the purpose. The rules were made from 2,145
quotes. Then 61 new shapes were priced with random materials, finishes, inserts, quantities and build times, in orders of 1
to 12 parts, and compared with rules that were already fixed:

| Technology | Quotes no rule was made from | Prices | Largest difference |
|---|---|---|---|
| SLA (resin) | 133, in 12 materials | $1.17 to $12,332.00 | $0.00 |
| MJF (nylon) | 60, in 4 materials | $4.07 to $5,632.00 | $0.00 |
| SLS (nylon) | 55, in 4 materials | $2.12 to $34,902.00 | $0.00 |
| FDM (plastic) | 65, in 12 materials | $3.16 to $9,093.70 | $0.00 |
| WJP (full-colour resin) | 50, in 2 materials | $6.91 to $20,287.85 | $0.00 |
| SLM (metal) | 51, in 3 materials | $9.71 to $35,232.00 | $0.00 |
| BJ (metal) | 45, in 1 material | $27.10 to $50,276.00 | $0.00 |

That was the third try. On the first set of unseen quotes 241 of 250 matched, with misses of a cent per piece; on the
second 302 of 315, with misses of up to $2.64 per piece on hollow BJ-316L parts and $1.06 on threaded inserts. Each time the
rule was corrected and a new set was read.

**Your model file** is measured by `jlcq` itself. For 148 of these quotes it started from the file, not from the form's
figures: 37 shapes, standing at an angle or drawn in CAD, and still every price was right. Over all 238 uploaded files:

- **STL, OBJ and 3MF**: volume and surface as on the form, the box within 0.03 mm, in the browser too. One part had two
  equally tight boxes, and the form took the other one.
- **STEP on the command line**: volume and surface as on the form, the box within 0.2 mm.
- **STEP in the browser**: ordinary parts come out within 0.2% of the form's volume. A free-form surface, such as a patch
  that fills an opening, can be flattened: one such part lost 12% of its volume. The page can't tell when that happens. For
  a part like that, load an STL file or use the command line.

What these figures don't cover:

- **Charges after an engineer's look at the part**, from $8 a piece by JLC3DP's help page. No form shows them, so nobody
  can check them here.
- **Delivery** is a table of prices read at 14 weights up to 5 kg for 20 countries. Between two weights the next heavier
  one counts. The packed weight was within 0.01 kg of the form's on all 62 orders compared.
- **Build time** matched on the 62 orders where the form showed it.

## Boards

Read from 2026-12-08 to 2026-12-24. The rates were made from these same quotes, so the table shows that the rules are
right, not how they do on orders nobody has measured.

| | Quotes | To the cent | The others |
|---|---|---|---|
| Bare boards | 277 | 277 | |
| Every option of the form, 1, 2, 4 and 6 layers | 1,279 | 1,279 | |
| Assembly, Economic and Standard | 240 | 233 | 1 to 2 cents; $22.17 on one |
| Single lines of the assembly price | 1,757 | 1,748 | 1 to 2 cents; the handling fee of that one |

- **The one miss.** JLCPCB adds a "Handing fee" when Standard assembly comes out hardly dearer than Economic. For one
  recorded board `jlcq` finds an Economic price $22.17 above JLCPCB's, so that fee is wrong.
- **6 layers in production quantities** rest on two sizes.
- **Not measured**, taken from help pages: X-ray above 10 parts, joints soldered before reflow, flex boards, several
  designs on an Economic order.
- **Components.** Their prices come from JLCPCB's part pages and change daily. The recorded assembly quotes test the fees only.

JLCPCB's rates of an earlier day are kept as `[[superseded]]` entries at the end of `params.toml`, so that old quotes stay
useful. The price of five small boards was $4 until December 2026 and is $2 now.

## How boards are priced

- **Promo prices** for 5 and 10 boards up to 102 × 102 mm: $2 and $5 with 1 or 2 layers; $2 and $8 with 4 layers up to about
  52 × 52 mm, $8 and $14 above; $32 and $47 with 6. Panels never get them.
- **Everything else** has an engineering fee and a rate per m², one pair for small batches and one for production. The
  switch is at 40 pieces with 1 or 2 layers and at 75 with 4. Boards are rounded up to $0.10.
- **Film and electrical test** come on top in production quantities.
- **Large boards** pay extra above 0.065 m² each, and again from 600 mm on.
- **Options** are mostly a fixed amount plus an amount per m².

[How printed parts are priced](prints.md#what-makes-the-price) is on their page, and the fees of assembly
[on theirs](assembly.md#economic-or-standard).
