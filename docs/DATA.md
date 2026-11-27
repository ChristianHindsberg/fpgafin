# Data: Nasdaq TotalView-ITCH 5.0 samples

This page lists the data the study uses, how to obtain it, what each
provider's terms say, and the limits of the data.

The study uses Nasdaq's free ITCH 5.0 sample files from
`https://emi.nasdaq.com/ITCH/Nasdaq%20ITCH/`. Each file is one full trading
day of order-by-order messages for every Nasdaq-listed symbol, binary,
gzipped. The format is described in the Nasdaq TotalView-ITCH 5.0
specification.

## Available files

Directory listing last checked 2026-10-26.

| File | Trading day | Compressed bytes | Role |
|---|---|---:|---|
| `S120825-v50.txt.gz` | 2025-12-08 (Mon) | 8,775,891,119 | **Primary week**; universe day |
| `S120925-v50.txt.gz` | 2025-12-09 (Tue) | 7,929,915,419 | Primary week |
| `S121025-v50.txt.gz` | 2025-12-10 (Wed) | 11,557,662,295 | Primary week |
| `S121125-v50.txt.gz` | 2025-12-11 (Thu) | 10,471,034,001 | Primary week |
| `S121225-v50.txt.gz` | 2025-12-12 (Fri) | 12,551,644,054 | Primary week |
| `S112825-v50.txt.gz` | 2025-11-28, day after Thanksgiving, early close | 4,735,308,661 | Second sealed Gate A day, v1 universe; excluded from training |
| `itch50_05_15.gz` | 2026-05-15 | 13.0 GB | Out-of-time 2026 |
| `itch50_05_18.gz` | 2026-05-18 | 16.2 GB | Out-of-time 2026 |
| `S061226-v50.txt.gz` | 2026-06-12 | 17.9 GB | Out-of-time 2026 |
| `01302019.NASDAQ_ITCH50.gz` | 2019-01-30 | 4,764,426,091 | T72 fresh day |
| `01302020.NASDAQ_ITCH50.gz` | 2020-01-30 | 5,597,158,940 | T70 fresh day |
| `S071321-v50.txt.gz` | 2021-07-13 | 5,996,745,270 | T70 fresh day |
| `03272019.NASDAQ_ITCH50.gz` | 2019-03-27 | 5,510,131,732 | T66 out-of-time day; T76 venue day |
| `07302019.NASDAQ_ITCH50.gz` | 2019-07-30 | 3,662,140,094 | T66 out-of-time day; T76 venue day |
| `S081321-v50.txt.gz` | 2021-08-13 | 4,889,328,604 | T66 out-of-time day |
| `10302019.NASDAQ_ITCH50.gz` | 2019-10-30, FOMC day | 3,872,931,242 | T70 fresh day |
| `12302019.NASDAQ_ITCH50.gz` | 2019-12-30 | 3,524,013,057 | T70 fresh day |
| `08302019.NASDAQ_ITCH50.gz` | 2019-08-30 | 4,075,649,457 | T72 fresh day |
| `S101819-v50.txt.gz` | 2019-10-18 | 3,951,201,663 | T72 fresh day |

- **Records.** Each day's `manifests/itch-<day>.json` holds the source URL,
  byte count, full SHA-256, decompressed size, number of directory symbols
  (12,102 to 12,138 on the December days), and the event count and SHA-256
  of every extracted symbol file. Days with their own universe also have
  `manifests/itch-universe-<day>.json`.
- **Hashes.** For the older files the server's `.md5sum` files return 404,
  so md5 and SHA-256 are computed locally.
- **Dates.** An ITCH file carries times of day but no calendar date. The
  date of each file outside the primary week was confirmed by comparing
  closing prices with published closes.
- **Raw files.** Each raw file was deleted after extraction; only the
  extracted data is kept. The files are still on the EMI server.
- **Extraction.** The primary week uses the v1 universe. The other days use
  a per-day universe plus the v1 symbols present.

The five consecutive December 2025 days are the primary corpus. Together they
are about 51 GB compressed. The parser reads `.gz` as a stream and keeps only
the selected symbols, so the decompressed day is never written to disk.

`scripts/reproduce.sh data` downloads the primary week and the three 2026
days and checks each SHA-256 against its manifest. `scripts/reproduce.sh
data-extra` downloads, hashes and extracts the older and sealed days listed
in `manifests/itch-extra-days.json`, then deletes each raw file.

**BX and PSX (T76).** The EMI server also has BX and PSX ITCH samples
(`Nasdaq%20BX%20ITCH`, `Nasdaq%20PSX%20ITCH`), but only 15 dates from
2018-01-30 to 2020-01-30: none in 2025. T76 uses 2019-03-27 and 2019-07-30,
the two dates that also have an extracted Nasdaq day. Both venues' files
parse with the unchanged ITCH 5.0 extractor. T76 routes takes across the
Nasdaq, BX and PSX books and takes the venue clocks as aligned.
`scripts/reproduce.sh data-venues` downloads the four files and checks each
SHA-256 against `manifests/itch-venues.json`.

## IEX DEEP+ (DPLS)

IEX HIST publishes DEEP+ pcaps for free under IEX's Historical Data Terms of
Use, under the feed name `DPLS` (`<date>_IEXTP1_DPLS1.0.pcap.gz`). IEX is a
different venue clock behind a 350 µs speed bump. The listing at
`https://iextrading.com/api/1.0/hist` has 465 days, from 2024-10-01 to
2026-10-15, median 9.5 GB per day.

- **Message set.** The DEEP+ specification v1.06
  (iex.io/documents/iex-deep-plus-specification) is order by order, with
  nanosecond timestamps: add, modify (with a flag that says whether
  priority is reset or kept), delete, execution, trade, trade break and
  clear book. Messages with the same timestamp come from one atomic event.
- **Coverage limits.** Only displayed orders appear. Non-displayed orders
  and the non-displayed parts of reserve orders are not in the book, but
  their trades are reported. Routed executions are not reported.
- **Consequence for the queue.** Queue position among displayed orders at a
  price is exact, since displayed interest has priority over non-displayed
  interest at the same price. IEX's large non-displayed (midpoint and
  D-Peg) volume is invisible until it trades.

Six days were downloaded, for the 16 v1 symbols. T77-T79 use five of them
(2025-12-08 was used only by earlier IEX work that is not kept in this
repository) ([T77](preregistrations/T77-saving-model-iex-routing.md),
[T78](preregistrations/T78-saving-model-iex-routing-2026.md),
[T79](preregistrations/T79-saving-model-iex-routing-11-28.md)). Each byte
count matches the listing; the pcaps were deleted after extraction.

| Day | Bytes | SHA-256 | Packets | Messages | Executions, non-displayed trades |
|---|---:|---|---:|---:|---|
| 2025-12-08 | 8,992,353,997 | `e4a7f8cb…d6ab` | 251,467,861 | 317,211,767 | 84,219, 94,700 |
| 2025-12-12 | 12,711,108,353 | `5fc7c8e9…be0a` | 335,524,535 | 477,645,531 | 79,416, 78,618 |
| 2026-05-15 | 11,905,260,029 | `1b917e61…c683` | 320,807,484 | 437,934,866 | 54,352, 84,519 |
| 2026-05-18 | 14,210,389,328 | `a5239f60…73a2` | 362,463,922 | 548,325,540 | 55,150, 86,666 |
| 2026-06-12 | 14,691,476,825 | `383413ae…46e1` | 365,035,280 | 585,437,814 | 64,816, 119,988 |
| 2025-11-28 | 4,313,169,306 | `03b0663a…2256` | 121,986,236 | 148,115,121 | 42,761, 35,437 |

- **Extraction checks.** All six days have 0 sequence gaps, 0 unknown
  references and 0 overfills, and every book is empty at the end of the
  day. There are 2 clamped timestamps on 2025-12-12 and one on 06-12.
- **Book gates.** Every book anomaly counter is zero except crossed-book
  events: 3 on 2025-12-08, 4 on 2025-12-12, 6 on 05-15, 4 on 05-18, 4 on
  06-12 and 0 on 11-28. The replay marks those events untradable.
- **Hashes and re-download.** The full SHA-256 values are in
  `manifests/iex-dpls-v1.json`. HIST links are pre-signed and expire, so
  the manifest gives the listing URL instead of a fixed link.
  `scripts/reproduce.sh data-iex` downloads each file and checks its size
  and SHA-256. Extraction (`src.commands.iex_extract`) is a separate step.

## Universe and replay quality (primary week)

**Pipeline** (each step about 2–3 minutes per day on a laptop):
`itch_extract scan` → `itch_extract universe` (first day only) →
`itch_extract extract` → `itch_dataset`.

**Universe.** Chosen from 2025-12-08 alone (`manifests/itch-universe-v1.json`):
round lot 100, last add price $5–$60, at least 5,000 executions, alphabetic,
top 16 by executions. The names are CETX, WVE, QBTS, SOXL, INTC, WBD, RGTI,
IREN, TQQQ, SOFI, BMNR, TWG, FULC, SMCI, RKLB, and CIFR.

**Book replay quality.**
- Every symbol-day rebuilds with zero unknown references, overfills, or
  duplicate references.
- Crossed books while the trading state is already T occur only around LULD
  reopenings: CETX on 12-08 (6,445 events) and 12-09 (102), and TWG on 12-08
  (3,367). Decisions and markouts skip non-tradable states.

## Fees and timestamps as documented by Nasdaq

Checked 2026-10-12. Quotes are verbatim.

**Price list in force for 2025-12-08 to 12-12.** Source: the Nasdaq Trader
"Price List - Trading" page,
`https://nasdaqtrader.com/Trader.aspx?id=PriceListTrading2`, as captured by
the Internet Archive on 2025-12-10 12:57:30 GMT (inside the sample week):
`https://web.archive.org/web/20251210125730/https://nasdaqtrader.com/Trader.aspx?id=PriceListTrading2`
(SHA-256 of the decompressed capture
`19d9e32e98000ddd06b4d37b29de217d3a734b7a29c0d0114b8b10d12634818a`). The
page warns that it "may be abbreviated" and points to Equity 7, Section 118
of the Nasdaq Rule Book as the comprehensive schedule. The last change to
Section 118 before the week was SR-NASDAQ-2025-094 (SEC Release 34-104331,
"operative on December 1, 2025"). It added only a non-displayed credit, and
that new tier is already on the 2025-12-10 capture.

From the 2025-12-10 capture, table "Rebate to Add Displayed Liquidity, Shares
Executed at or Above $1.00 (based on consolidated U.S. average daily share
volume)":

| Tier (verbatim) | Credit per share |
|---|---|
| "Greater than 1.50% add" (highest) | $0.00305 |
| intermediate volume tiers (Tape C rates) | $0.0030 down to $0.0022 |
| "Greater than 0.10% added" (one of three $0.0020 tiers) | $0.0020 |
| "All other firms" (default) | "$0.0018 for Tape A & B Securities", "$0.0013 for Tape C Securities" |

Table "Fees to Remove Liquidity, Shares Executed at or above $1.00": "All
MPIDs", "$0.0030" (liquidity code R or 3). Removing midpoint liquidity is also
$0.0030. There are additional supplemental credits of $0.00005 to $0.00015
on top of these tiers, and the Designated Retail credits are separate
($0.00325 to $0.0033).

What this means for `itch-v1`:
- The taker fee of $0.0030 is the standard remove fee. It is confirmed.
- The maker rebate of $0.0020 is the "Greater than 0.10% added" tier. A
  member only gets it by adding more than 0.10% of consolidated volume. A
  member with no volume tier gets the default: $0.0013 in Tape C
  (Nasdaq-listed) and $0.0018 in Tapes A and B. The displayed-add credit
  ranges from $0.0013 to $0.00305 per share.
- The universe manifest does not record each symbol's tape. Some of the 16
  symbols are probably not Nasdaq-listed (SOXL on NYSE Arca, for example);
  this was not checked against the data.

**ITCH timestamp.** Source: *Nasdaq TotalView-ITCH 5.0* specification,
`https://www.nasdaqtrader.com/content/technicalsupport/specifications/dataproducts/NQTVITCHSpecification.pdf`
(latest revision-log entry "April 28, 2023: Nasdaq TotalView-ITCH
Version 5.0"; HTTP Last-Modified 2026-09-21; SHA-256
`45e0531d1b4b3beb886e9618b2ab824a5aa9bda3a99c0dff03509306e68aacc3`).
- Data Types: "Timestamps are represented as nanoseconds since midnight". On
  the order messages (A, F, E, C, X, D) the Timestamp field reads only
  "Nanoseconds since midnight".
- The only messages whose timestamp says what event it marks are the Stock
  Directory and Operational Halt: "Time at which the directory message was
  generated" and "Time at which the Operational Halt message was generated".
- On ordering: "The TotalView ITCH feed is made up of a series of sequenced
  messages". The FPGA feed "is guaranteed to disseminate payload messages in
  the same exact order as the software-based version".

The *Nasdaq TotalView-ITCH FAQ* (© 2024, "1634-Q24"; Internet Archive
capture of 2025-02-06,
`https://web.archive.org/web/20250206122726/https://www.nasdaqtrader.com/Content/TechnicalSupport/FAQs/ITCH_FAQ.pdf`)
has no question on timestamps or message ordering.

**Conclusion.** Neither Nasdaq document says whether the order-message
timestamp is the matching-engine event time or the publication time, or that
the sequence is the matching engine's processing order. The study treats it
as one exchange-side clock in feed sequence order, as
[RESEARCH_CONTRACT.md](RESEARCH_CONTRACT.md) "Units and clocks" does. This
risk stays open.

## Licences and redistribution

Terms pages read 2026-11-02. This section records what each provider
states; it is not legal advice.

The repository ships no market data. No raw file and no per-order derived
data (extracted symbol files, datasets, books, labels) is committed for any
source, because no provider's terms grant permission to redistribute them.
`data/` and `results/` are ignored by Git. What is committed is aggregates:
a hashed snapshot of result tables, the tables in `docs/`, and manifests
holding file names, byte counts, hashes and event counts. To reproduce,
download each source from the provider, under the provider's terms
(`scripts/reproduce.sh`, `docs/REPRODUCE.md`).

### Nasdaq TotalView-ITCH 5.0 samples (Nasdaq, BX, PSX)

The files download without registration from `https://emi.nasdaq.com/ITCH/`.
The directory listing carries no licence or readme (checked 2026-11-02). The
general notice for Nasdaq's sites is "Copyright, Trademarks and Disclaimers"
(`https://nasdaqtrader.com/Trader.aspx?id=CopyDisclaimMain`): Nasdaq owns
the content, and use beyond a personal, non-commercial copy needs Nasdaq's
prior written consent. Licensed (non-sample) historical ITCH is a separate
product under the Nasdaq Global Data Agreement. No terms specific to the
sample files were found.

### IEX DEEP+ (DPLS) via IEX HIST

The terms are the IEX Historical Data Terms of Use,
`https://www.iex.io/products/market-data-connectivity/hist-terms`. IEX
states that it has the exclusive proprietary rights in the historical data.
Anyone who distributes or provides access to it must show the notice "Data
provided for free by IEX. By accessing or using IEX Historical Data, you
agree to the IEX Historical Data Terms of Use." The terms also say the data
is a reference point, not a basis for trading decisions. They say nothing
explicit about derived or aggregate data. Material that shows IEX-derived
results should carry the notice above.

### Yahoo Finance daily closes (date check)

Daily closes from Yahoo Finance were used only to confirm the trading date
of each sample file; they are not an input to any model or result. The Yahoo
Terms of Service (`https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html`)
restrict automated collection, commercial use and redistribution. No Yahoo
data is committed: the two comparison tables are left out of the results
snapshot.

## Known limitations

- **One training week, one training regime.** The frozen `itch-v1` models use
  only the five December 2025 days. Three 2026 days, the 2019–2021 days and
  2025-11-28 (a second sealed day) are used for out-of-time and
  evaluation-only checks, but they do not enlarge the training sample.
  The free EMI listing (as of 2026-10-26) has no more 2020, 2021, 2025 or
  2026 files and its 2018 files return 404, so no unused day remains.
- **ITCH is the exchange's outbound feed.** It has one timestamp per message
  and no participant receive time. Feed delay is modeled, not observed.
- **Hidden liquidity appears only when it executes (P messages).** Displayed
  queue position is exact. Fills against hidden or midpoint interest are not
  modeled as fills of a displayed order.
- **Nasdaq is one venue among many US equity venues.** The study measures
  queue dynamics on Nasdaq's book only. It is not a consolidated NBBO.
