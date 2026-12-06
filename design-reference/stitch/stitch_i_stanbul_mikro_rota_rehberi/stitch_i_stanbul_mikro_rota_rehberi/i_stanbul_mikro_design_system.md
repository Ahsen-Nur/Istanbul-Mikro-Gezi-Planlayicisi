---
name: "İstanbul Mikro — Design System"
description: "Kültür ve şehir yaşamı dergisi estetiğini gerçek harita kullanılabilirliğiyle birleştiren, sıcak krem zeminli ve koyu orman yeşili-kiremit vurgulu İstanbul mikro rota planlama tasarım sistemi."
---

## Overview

**İstanbul Mikro**, yapay zekâ destekli kişisel şehir rehberi ve mikro rota planlama uygulamasıdır. Tasarım dili, nitelikli bir kültür-seyahat dergisinin editoryal zarafetini Google Maps düzeyinde net harita ve durak kullanılabilirliğiyle birleştirir.

- **Kişilik:** Güvenilir, dingin, entelektüel, yerel ve rafine.
- **Hedef Kitle:** İstanbul'u klişe turist listelerinin ötesinde; mimarisi, mahalle dokusu, lezzet durakları ve yürüyüş ritmiyle keşfetmek isteyen kent gezginleri ve İstanbullular.
- **Görsel Yaklaşım:** Kırık beyaz ve sıcak krem zeminler üzerinde koyu orman yeşili birincil aksiyonlar, kiremit/terracotta vurgular, karakterli serif başlıklar, yüksek okunaklı modern sans-serif arayüz metinleri ve gerçek İstanbul fotoğrafçılığı.

## Colors

Renk paleti İstanbul'un tarihi dokusundan, Boğaz korularından ve kiremit çatılarından ilham alır. Açık mod varsayılandır; tüm metin ve yüzey eşleşmeleri WCAG AA kontrast standartlarını karşılar.

- **Primary (Koyu Orman Yeşili):** Ana eylem butonları, seçili rota durakları, aktif navigasyon göstergeleri ve güven veren odak noktaları.
- **Secondary (Kiremit / Terracotta):** Rota üzerindeki önemli vurgular, aktif kategori etiketleri, başlangıç/bitiş işaretleyicileri ve sıcak editoryal detaylar.
- **Surface & Background (Kırık Beyaz ve Sıcak Krem):** Göz yormayan, kağıt dokusu hissi veren katmanlı yüzeyler.
- **Durum Renkleri:** Yalnızca veri doğrulama ve rota durumu bildirimleri için (`success`: doğrulanmış mekan/rota, `warning`: tahmini süre/mesafe, `error`: eksik bilgi veya hata).

```yaml
colors:
  success: "#1F6E43"
  on-success: "#FFFFFF"
  success-container: "#E3F2E8"
  on-success-container: "#0B3B20"
  warning: "#9A5B13"
  on-warning: "#FFFFFF"
  warning-container: "#FDF1E0"
  on-warning-container: "#5A3204"
  light:
    primary: "#1B4332"
    on-primary: "#FFFFFF"
    primary-container: "#E6EFEA"
    on-primary-container: "#0E3727"
    secondary: "#A13F26"
    on-secondary: "#FFFFFF"
    secondary-container: "#FFEDE9"
    on-secondary-container: "#741F08"
    tertiary: "#401B1B"
    on-tertiary: "#FFFFFF"
    tertiary-container: "#F5E6E5"
    on-tertiary-container: "#401B1B"
    error: "#BA1A1A"
    on-error: "#FFFFFF"
    error-container: "#FFDAD6"
    on-error-container: "#93000A"
    background: "#FBF9F5"
    on-background: "#1B1C1A"
    surface: "#FBF9F5"
    surface-dim: "#EAE8E4"
    surface-bright: "#FFFFFF"
    surface-container-lowest: "#FFFFFF"
    surface-container-low: "#F5F3EF"
    surface-container: "#EFEEEA"
    surface-container-high: "#EAE8E4"
    surface-container-highest: "#E4E2DE"
    on-surface: "#1B1C1A"
    surface-variant: "#DDE4DE"
    on-surface-variant: "#414844"
    outline: "#717973"
    outline-variant: "#D5D4CE"
    inverse-surface: "#1B1C1A"
    inverse-on-surface: "#F5F3EF"
    inverse-primary: "#A5D0B9"
    shadow: "#000000"
    scrim: "#0E1A14"
```

## Typography

Başlıklarda editoryal karakter ve zamansızlık sağlayan **Playfair Display**, arayüz metinleri ve harita kontrollerinde yüksek okunabilirlik sunan **Raleway**, sayısal mesafe/süre ve koordinat verilerinde ise **Red Hat Mono** kullanılır. Tüm fontlar Türkçe karakter setini (`ğ, ü, ş, ı, İ, ö, ç`) eksiksiz destekler.

```yaml
typography:
  display-lg:
    fontFamily: "Playfair Display"
    fontSize: 52px
    fontWeight: 600
    lineHeight: 58px
    letterSpacing: -0.5px
  display-lg-mobile:
    fontFamily: "Playfair Display"
    fontSize: 32px
    fontWeight: 600
    lineHeight: 38px
    letterSpacing: -0.25px
  headline-lg:
    fontFamily: "Playfair Display"
    fontSize: 36px
    fontWeight: 600
    lineHeight: 44px
    letterSpacing: -0.25px
  headline-lg-mobile:
    fontFamily: "Playfair Display"
    fontSize: 26px
    fontWeight: 600
    lineHeight: 32px
    letterSpacing: -0.15px
  headline-md:
    fontFamily: "Playfair Display"
    fontSize: 26px
    fontWeight: 600
    lineHeight: 32px
    letterSpacing: -0.1px
  headline-sm:
    fontFamily: "Playfair Display"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 26px
    letterSpacing: 0px
  title-lg:
    fontFamily: "Raleway"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 26px
    letterSpacing: 0px
  title-md:
    fontFamily: "Raleway"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Raleway"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 26px
    letterSpacing: 0px
  body-md:
    fontFamily: "Raleway"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 22px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Raleway"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 20px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Raleway"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0.1px
  label-md:
    fontFamily: "Raleway"
    fontSize: 12px
    fontWeight: 600
    lineHeight: 16px
    letterSpacing: 0.3px
  label-sm:
    fontFamily: "Raleway"
    fontSize: 11px
    fontWeight: 600
    lineHeight: 14px
    letterSpacing: 0.4px
  mono-sm:
    fontFamily: "Red Hat Mono"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0px
```

## Layout & Spacing

Masaüstünde maksimum `1280px` (harita bölünmüş görünümünde tam genişlik `1440px`) genişliğinde akışkan 12 sütunlu ızgara kullanılır. 4px tabanlı, 8px ritimli boşluk ölçeği uygulanır. Bölümler arasında ince `1px` ayırıcı çizgiler (`outline-variant`) ve cömert nefes alma alanları tercih edilir.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 48px
  page-margin: 24px
```

## Elevation & Depth

Ağır gölgeler ve yapay 3D efektler yerine **tonal katmanlama** (`surface` → `surface-container-low` → `surface-container-lowest`) ve ince `1px` saç çizgisi kenarlıklar (`border-light-outline-variant`) kullanılır. Yalnızca harita üzerindeki yüzer kontroller ve seçili durak kartları çok hafif, sıcak nötr ortam gölgesi taşır. Cam efekti (`backdrop-blur`) kullanılmaz; her yüzey opak ve nettir.

## Shapes

Keskin kurumsal köşeler veya aşırı yuvarlak balonlar yerine dergi ve harita estetiğine uygun ölçülü yuvarlatmalar kullanılır. Kartlar `12px` (`md`), butonlar ve form alanları `8px` (`DEFAULT`), etiketler ve harita rozetleri `9999px` (`full`) veya `6px` (`sm`) köşe yarıçapına sahiptir.

```yaml
rounded:
  sm: 6px
  DEFAULT: 8px
  md: 12px
  lg: 16px
  xl: 24px
  full: 9999px
```

## Motion & Micro-interaction

Geçişler hızlı, ölçülü ve doğaldır. Durum değişimleri anında tepki verir; durak seçimi ve harita odaklanması yumuşak bir yavaşlama eğrisiyle gerçekleşir. `prefers-reduced-motion` tercihi her zaman desteklenir.

```yaml
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 240ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  surface-exit:
    duration: 160ms
    delay: 0ms
    timingFunction: cubic-bezier(0.3, 0, 1, 1)
```

## Voice & Content Strategy

- **Dil:** Tüm arayüz metinleri doğal, akıcı ve güncel Türkçedir. İngilizce terim, yer tutucu veya uydurma veri kullanılmaz.
- **Üslup:** Editoryal, rehberlik eden, abartısız ve güvenilir ("İstanbul'u kendi ritminde keşfet", "Rotanı oluştur", "Bilgi doğrulanmadı").
- **Veri Şeffaflığı:** Doğrulanmış, tahmini ve eksik mekan bilgileri açık etiketlerle ayrılır; açılış saatleri veya yürüyüş süreleri uydurulmaz.
- **Eylem Etiketleri:** Net fiil ifadeleri ("Rotamı oluştur", "Rotayı aç", "Favorilerden çıkar").

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Chip** → `@components/chip.html` — `chip-action`, `chip-input`, `chip-with-icon`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
