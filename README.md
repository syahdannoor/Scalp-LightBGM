# Scalp LightBGM

XAUUSD scalping indicator untuk **MetaTrader 5** — model LightGBM binary classifier (BUY vs SELL) yang **dijalankan native di MT5**, tanpa Python, tanpa proses eksternal.

Model dilatih di Python (`scalp_lgbm.py --train`), lalu otomatis di-regenerasi ke MQL5 lewat `gen_mql5.py` setelah setiap retrain.

## Fitur

- **LightGBM native di MT5** — 145 decision tree (N_MAX=16) embedded langsung di file `.mq5`. Tidak perlu runtime Python, tidak perlu koneksi eksternal. Eksekusi instan di chart.
- **43 fitur multi-timeframe** — dihitung dari data `PERIOD_M15` + `PERIOD_H1`: price action, momentum (RSI/MACD/Stochastic), Bollinger, Keltner, squeeze, EMA, Supertrend, ADX(14) + DI spread, SMC (Break of Structure + Fair Value Gap), vol regime, time-of-day, dan H1 context.
- **Signal BUY / SELL** — arrow (warna biru = BUY, merah = SELL) digambar di bar terakhir hanya jika confidence ≥ threshold.
- **SL / TP otomatis berbasis ATR** — SL = `ATR × InpSL_ATR`, TP = `SL × InpTP_RR`.
- **Dashboard panel** — key-value panel (11 baris) di pojok chart menampilkan: Model + versi, Filter gate %, Signal (Buy/Sell/Wait_Buy/Wait_Sell), Entry, TP, SL, Confidence, SuperTrend (UP/DOWN @ harga), Posisi Aktif + Lot + net break-even price (total P&L = 0 saat semua posisi symbol ini ditutup bersama).
- **Confidence gating** — `InpConfidence` default 0.8. Jika confidence di bawah itu, signal jadi `Wait_Buy` / `Wait_Sell` (tidak ada arrow).
- **Full user input** — semua parameter (lookback, confidence, SL/TP ATR, periode RSI/BB/KC/Supertrend, posisi panel, warna) bisa diubah via indicator properties.

## Cara Kerja

Diagram mekanisme di bawah menjelaskan alur lengkap per tick / per bar baru, dari collect data hingga hasil analisa.

## Diagram Mekanisme

Alur lengkap dari collect data hingga hasil analisa, per tick / per bar baru.

```mermaid
flowchart TD
    TICK["OnCalculate()<br/>(setiap tick & bar baru)"] --> GUARD{"rates_total >=<br/>InpLookback + 10 ?"}
    GUARD -- "tidak" --> RET["return (data belum cukup)"]
    GUARD -- "ya" --> COPY15["Copy M15 (InpLookback=400 bar)<br/>CopyOpen/High/Low/Close"]
    COPY15 --> COPY1["Copy H1 (InpH1_lookback=600 bar)<br/>CopyOpen/High/Low/Close"]

    COPY1 --> FEAT["ComputeFeatures() → 43 fitur<br/>price action, RSI, MACD, Stoch, BB, KC, EMA,<br/>Supertrend, ADX(14), DI spread, SMC (BOS/FVG), vol regime,<br/>time-of-day, H1 context"]
    FEAT --> TF["FillTimeFeatures(0)<br/>hour sin/cos, London/NY, Asia session"]

    TF --> PRED["TreePredict(f)<br/>walk 145 tree → Σ leaf_value = raw (log-odds)"]
    PRED --> SIG["Sigmoid(raw) → P(BUY)"]
    SIG --> CONF["conf = max(P, 1−P)"]
    CONF --> DIR{"P >= 0.5 ?"}
    DIR -- "ya" --> BUY["pred = BUY"]
    DIR -- "tidak" --> SELL["pred = SELL"]

    BUY --> ST["Supertrend recompute<br/>st_dir, st_price (flip level)"]
    SELL --> ST
    ST --> ATR["ATR(14) M15 = Σ(TR)/14"]
    ATR --> SLTP["SL dist = ATR × InpSL_ATR<br/>TP dist = SL dist × InpTP_RR<br/>SL/TP dari close bar forming"]

    SLTP --> GATE{"conf >= InpConfidence (0.80) ?"}
    GATE -- "ya" --> SIGL["signal = Buy / Sell<br/>(draw arrow di bar terakhir)"]
    GATE -- "tidak" --> WAIT["signal = Wait_Buy / Wait_Sell<br/>(no arrow, status hold)"]

    SIGL --> POS["Baca SEMUA posisi akun symbol ini<br/>Σvol_buy vs Σvol_sell → net delta"]
    WAIT --> POS
    POS --> BEP["net BEP = (Σ_openvol_buy − Σ_openvol_sell) / net delta<br/>denom ≈ 0 → hedge penuh, BEP = n/a"]

    BEP --> PANEL["DrawPanel (11 baris)<br/>Model, Filter, Signal, Entry, TP, SL, Conf,<br/>SuperTrend, Posisi Aktif, Lot, net BEP"]
    PANEL --> DRAW["Gambar arrow BUY/SELL di bar terakhir<br/>(jika trade_ok) + update buffers prob/conf"]
```

**Catatan alur:**
- `m15_idx = n15−1`, `hidx = nh1−1` → fitur selalu dihitung pada **bar forming** (M15 terakhir, H1 yang open-time-nya align).
- `raw` = penjumlahan leaf value dari 274 tree; `Sigmoid` → probabilitas, `max(P,1−P)` → confidence.
- Arrow hanya digambar saat `conf ≥ InpConfidence` (default 0.8); di bawah itu status `Wait_*`, tidak ada panah.
- ADX(14) dihitung via Wilder RMA single-pass (O(n)), `adx_14` (f[25]) + `di_spread` (f[26]) — PDI − MDI, semakin besar = satu arah DOM lebih dominan.
- Net BEP menghitung break-even gabungan semua posisi open symbol ini (hedge-aware); kalau net delta ≈ 0 (hedge penuh) P&L konstan → `n/a`.

Setiap tick & setiap bar baru, `OnCalculate` melakukan:

1. **Copy data** — `CopyOpen/High/Low/Close` dari `PERIOD_M15` (default 400 bar) dan `PERIOD_H1` (default 600 bar).
2. **Hitung 43 fitur** (`ComputeFeatures` + `FillTimeFeatures`) pada bar M15 terakhir + bar H1 terakhir.
3. **Tree prediction** (`TreePredict`) — feed vektor 43 fitur ke 145 tree. Setiap tree: mulai dari root, bandingkan fitur vs threshold, turun ke anak kiri/kanan, sampai leaf → ambil leaf value. Semua leaf value di-sum.
4. **Sigmoid** — `Sigmoid(sum)` → `P(BUY)` di `[0,1]`.
5. **Confidence** — `max(P, 1-P)`.
6. **ATR untuk SL/TP** — Wilder ATR(14) dari M15. SL jarak = `ATR × InpSL_ATR`, TP = `SL × InpTP_RR`.
7. **Gambar signal** — jika confidence ≥ threshold → arrow BUY/SELL + entry/TP/SL di panel. Kalau tidak → status `Wait_Buy`/`Wait_Sell`.
8. **Update dashboard panel** — key-value panel di-render ke chart.

## Logika / Model

### Fitur (43 dimensi)

| # | Fitur | Definisi |
|---|-------|----------|
| 0–3 | `ret_1/3/5/10` | Return close vs close N bar lalu |
| 4–7 | `range/body/wick_up/wick_dn` | Bar anatomy sebagai % dari close |
| 8 | `rsi14` | RSI(14) 0–100 (SMA gain/loss) |
| 9–11 | `macd/macd_sig/macd_hist` | MACD EMA12−EMA26, signal EMA9, histogram |
| 12–13 | `stoch5/stoch5_d` | Stochastic %K(5) / %D(3) |
| 14–15 | `bb_pos/bb_width` | Bollinger %B(20) + width proxy |
| 16–18 | `kc_pos/sqz_on/sqz_mom` | Keltner position + squeeze (BB in KC ±1.5) |
| 19–21 | `ema9/ema21/ema_cross` | EMA9, EMA21, selisihnya (trend M15) |
| 22–24 | `st_dir/st_up_dist/st_dn_dist` | Supertrend(10, 3.0) direction + jarak band |
| 25 | `adx_14` | ADX(14) Wilder RMA — kekuatan tren (0–100) |
| 26 | `di_spread` | PDI(14) − MDI(14) — arah dominasi (+ = bullish, − = bearish) |
| 27–28 | `bos_up/bos_dn` | SMC: close > 3-bar high / < 3-bar low |
| 29–30 | `fvg_up/fvg_dn` | SMC: Fair Value Gap (2-bar gap) |
| 31–32 | `vol_short/vol_regime` | Avg range(5) + ratio vs avg range(20) |
| 33–34 | `hour_sin/hour_cos` | Time-of-day encoding |
| 35–36 | `london_ny/asia_session` | Session flags (13–18h / 0–7h) |
| 37 | `h1_ret` | H1 1-bar return |
| 38 | `h1_ema_cross` | H1 EMA9−EMA21 |
| 39 | `h1_atr` | H1 ATR(14)/close |
| 40 | `h1_st_dir` | H1 Supertrend direction |
| 41 | `h1_bb_pos` | H1 Bollinger %B |
| 42 | `h1_vol_regime` | H1 ATR / mean ATR(50) |

Fitur di-sanitasi: `fillna(0).clip(-100, 100)` untuk NaN guard.

### Prediksi

```
raw = Σ (leaf_value dari tiap tree)   # 145 tree
P(BUY) = Sigmoid(raw)
confidence = max(P(BUY), 1 − P(BUY))
```

- Jika `confidence ≥ InpConfidence` (default 0.8) → signal aktif (BUY/SELL) + arrow + SL/TP.
- Jika `confidence < InpConfidence` → `Wait_Buy` / `Wait_Sell` (direction known tapi belum confident).

### Tree data

Setiap tree disimpan sebagai array zero-padded ke `N_MAX=16`:

- `T<n>_feat[i]` — index fitur untuk internal node i
- `T<n>_thr[i]` — split threshold (value ≤ threshold → kiri)
- `T<n>_lc[i]` / `T<n>_rc[i]` — left/right child; negative = leaf index+1
- `T<n>_lv[i]` — leaf value
- `T<n>_ni` — jumlah internal node tree ini

## Struktur File

```
ScalpLightBGM/
├── ScalpLGBM.mq5     # Indicator MQL5 (siapkan ke MQL5/Indicators/)
└── README.md
```

## Install

1. Buka MT5 → `File` → `Open Data Folder`.
2. Copy `ScalpLGBM.mq5` ke `MQL5/Indicators/`.
3. Buka MetaEditor → refresh → compile `ScalpLGBM.mq5` (atau biarkan MT5 auto-compile).
4. Drag indicator ke chart XAUUSD (M15 atau H1).
5. Set input sesuai kebutuhan (default sudah reasonable: confidence 0.8, SL 1.5×ATR, TP 2.0×SL, ATR 14).

## Retrain Model

```bash
python scalp_lgbm.py --train   # generate model baru
python gen_mql5.py             # regenerate ScalpLGBM.mq5 dari model
```

Setelah retrain, ganti file `.mq5` di `MQL5/Indicators/` dan compile ulang.

### Model Stats (43-feat ADX, 2026-12-31 retrain, 292 trees)

| Item | Nilai |
|------|-------|
| Trees | 292 |
| Fitur | 43 |
| F1 | 0.794 |
| Train window | 180 hari |
| Sweet spot | conf 0.80 → 501 tr / 97.8% WR / PF 71.9 / MaxDD 0.28% |

### Confidence Sweep (180 hari, 11717 bars M15, 292-tree model)

| conf | trades | WR% | PF | MaxDD% |
|------|--------|-----|------|--------|
| 0.50 | 957 | 87.5 | 15.53 | 2.63 |
| 0.55 | 887 | 89.7 | 18.53 | 1.60 |
| 0.60 | 824 | 91.7 | 23.50 | 1.51 |
| 0.65 | 753 | 94.0 | 26.62 | 1.54 |
| 0.70 | 671 | 95.2 | 30.06 | 1.56 |
| 0.75 | 588 | 96.3 | 37.80 | 0.58 |
| **0.80** | **501** | **97.8** | **71.87** | **0.28** ← default |
| 0.90 | 273 | 99.6 | 314.72 | 0.36 (cherry-pick, <400 tr) |

> 0.80 chosen: ~2.8 tr/day, 97.8% WR, PF 71.9, DD 0.28%. 0.90 over-cherry-picks (1.5/day).
> Re-sweep after every retrain — model calibration shifts.

### Timezone fix (2027-01-01)

Fitur 33–36 (`hour_sin`, `hour_cos`, `london_ny`, `asia_session`) dihitung dari **WIB hour (UTC+7)** saat Python training. Sebelumnya `FillTimeFeatures` MQL5 pakai `iTime(...).hour` = jam broker-LOCAL (HFM: UTC+2 winter / UTC+3 DST) — off 4–5 jam vs training, bikin arah sinyal live terbalik (SELL pas uptrend, BUY pas downtrend).

Fix: konversi broker-local → UTC → WIB sebelum isi 4 fitur itu:
```mql5
datetime t_utc = iTime(_Symbol, PERIOD_CURRENT, shift) - (TimeCurrent() - TimeGMT());
int hour_wib = (utc.hour + 7) % 24;
```
Jangan pernah pakai `iTime(...).hour` langsung untuk fitur model — selalu konversi dulu ke WIB.

## Input Parameters

| Parameter | Default | Keterangan |
|-----------|---------|------------|
| `InpLookback` | 400 | Bar M15 untuk warmup fitur |
| `InpH1_lookback` | 600 | Bar H1 untuk context fitur |
| `InpADX_per` | 14 | Periode ADX(14) Wilder — kekuatan tren + DI spread |
| `InpConfidence` | 0.8 | Min confidence (0–1) untuk show arrow. Re-swept 2026-12-31 (292-tree model): 0.8 → 501 tr / 97.8% WR / PF 71.9 / DD 0.28% |
| `InpSL_ATR` | 1.5 | SL jarak = ATR × multiplier |
| `InpTP_RR` | 2.0 | TP = SL × RR |
| `InpATR_per` | 14 | ATR period (SL/TP sizing) |
| `InpST_per` | 10 | Supertrend period |
| `InpST_mult` | 3.0 | Supertrend ATR multiplier |
| `InpRSI_per` | 14 | RSI period |
| `InpBB_per` | 20 | Bollinger period |
| `InpKC_per` | 20 | Keltner period |
| `InpH1_ATR_per` | 14 | H1 ATR period |
| `InpH1_vol_reg` | 50 | H1 vol regime period |
| `InpVol_per` | 5 | Short-term vol period |
| `InpVol_reg` | 20 | M15 vol regime period |
| `InpCommentPosition` | 0 | Filter posisi panel (0 = semua posisi symbol ini) |
| `InpPanelCorner` | CORNER_LEFT_UPPER | Sudut panel |
| `InpPanelX/Y` | 8 / 20 | Panel offset (px) |
| `InpPanelFont` | 9 | Panel font size |
| `InpPanelBg` | C'25,25,30' | Warna background panel |
| `InpPanelText` | WhiteSmoke | Warna teks panel |
| `InpPanelUp` | LimeGreen | Warna buy / positif |
| `InpPanelDn` | Tomato | Warna sell / negatif |
| `InpPanelFlat` | Gray | Warna netral / no-trade |

## Daftar Perintah

| Perintah | Keterangan |
|----------|------------|
| `python scalp_lgbm.py --train` | Retrain model LightGBM + auto-generate MQL5 |
| `python gen_mql5.py` | Regenerasi `ScalpLGBM.mq5` dari model JSON |
| `python noru_trade.py --news-tools` | **6-tool macro fundamental context** (Cleveland Fed, Atlanta Fed, FRED, NY Fed, TIC, St. Louis Fed) — bias Bullish/Bearish/Neutral untuk XAUUSD |

### `noru_trade.py --news-tools` detail

```
═══════════════════════════════════════
  NORU NEWS TOOLS — US Macro Context
═══════════════════════════════════════
  1. Cleveland Fed Inflation Nowcasting  → MoM/YoY delta → bias
  2. Atlanta Fed GDPNow                  → GDP % SAAR → bias
  3. FRED DGS10/DGS30/DGS5 + CPIAUCSL   → yield → bias
  4. NY Fed SOFR/EFFR/TGCR/OBFR/RRP     → likuiditas USD → bias
  5. Treasury TIC (mfhhis01.csv)        → foreign holdings → konteks
  6. St. Louis Fed On The Economy RSS   → narasi kualitatif
═══════════════════════════════════════
  Aggregate Bias: BULLISH / BEARISH / NEUTRAL
  + Risk reminder (2%, SL wajib)
═══════════════════════════════════════
```

**Catatan:**
- FRED dapat terblokir (urllib) — fallback manual link disediakan di output.
- St. Louis Fed RSS — jika tidak ada artikel, tampilkan manual URL.
- Semua sumber dijalankan paralel (ThreadPoolExecutor, timeout 25s/sumber).

## Lisensi

MIT — lihat `LICENSE` (opsional).
