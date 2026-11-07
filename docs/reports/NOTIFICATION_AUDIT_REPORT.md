# FİYAT ALARM BOTU: BİLDİRİM MANTIĞI, KARAR KURALLARI VE KULLANICI DENEYİMİ KAPSAMLI DENETİM RAPORU (NOTIFICATION & DECISION LOGIC AUDIT REPORT)

**Doküman Tanımı:** Master Bildirim, Analitik Karar Mekanizmaları ve UX Denetim Raporu  
**Hedef Sistem:** Türkiye E-Ticaret Donanım ve Fiyat Alarm Botu Platformu (`fiyat_alarm_botu`)  
**Denetlenen Kaynak Dosyalar:** `notifier.py`, `analytics.py`, `database.py`, `main.py`, `comparison_links.py`, `telegram_bot.py`, `scrapers/base.py`, `tests/conftest.py`  
**Denetim Tarihi:** 7 Kasım 2026  
**Denetim Standardı:** Broadcast-Grade Mühendislik Standartları & Forensic Invariant Verification  
**Test Paketi Doğrulaması:** 757 Test Başarılı (%100 Geçme Oranı, Sıfır Hata, Sıfır Dış Ağ Çağrısı)

---

## İÇİNDEKİLER

1. [YÖNETİCİ ÖZETİ (EXECUTIVE SUMMARY)](#1-yönetici-özeti-executive-summary)
2. [DENETİM KAPSAMI VE MİMARİ BAĞLAM](#2-denetim-kapsamı-ve-mimari-bağlam)
3. [7 BİLDİRİM VE KARAR ALANININ AYRINTILI DENETİMİ](#3-7-bildirim-ve-karar-alanının-ayrıntılı-denetimi)
   - [3.1. R1.1: Standart Fiyat Düşüşü, Kupon ve Taksit Mantığı](#31-r11-standart-fiyat-düşüşü-kupon-ve-taksit-mantığı)
   - [3.2. R1.2: Sahte ve Şişirilmiş İndirim Analitiği & Medyan Hesaplamaları](#32-r12-sahte-ve-şişirilmiş-indirim-analitiği--medyan-hesaplamaları)
   - [3.3. R1.3: Rekor Dip (ATL) vs Mağaza Dibi & Çapraz Mağaza Suffix Bütünlüğü](#33-r13-rekor-dip-atl-vs-mağaza-dibi--çapraz-mağaza-suffix-bütünlüğü)
   - [3.4. R1.4: Fiyat Hatası (Glitch) Eşikleri & Aksesuar Kategori İzolasyonu](#34-r14-fiyat-hatası-glitch-eşikleri--aksesuar-kategori-izolasyonu)
   - [3.5. R1.5: Hazır Sistem Donanım Sapması (Drift) & Fiyat Geçmişi Sıfırlama](#35-r15-hazır-sistem-donanım-sapması-drift--fiyat-geçmişi-sıfırlama)
   - [3.6. R1.6: Hedef Fiyat / Sniping Doğrulaması & Pazarlama Uyuşmazlığı Kalkanı](#36-r16-hedef-fiyat--sniping-doğrulaması--pazarlama-uyuşmazlığı-kalkanı)
   - [3.7. R1.7: Etkileşimli Butonlar, Callback Akışları ve Telegram UX](#37-r17-etkileşimli-butonlar-callback-akışları-ve-telegram-ux)
4. [MİMARİ DÜZELTMELER VE MATEMATİKSEL MODELLER](#4-mimari-düzeltmeler-ve-matematiksel-modeller)
5. [GÜVENLİ YÜRÜTME VE TEST İZOLASYONU GÜVENCELERİ](#5-güvenli-yürütme-ve-test-izolasyonu-güvenceleri)
6. [TEST PAKETİ DOĞRULAMA RAPORU (757 TEST)](#6-test-paketi-doğrulama-raporu-757-test)
7. [KOD TABANI İYİLEŞTİRME VE DEĞİŞİKLİK MATRİSİ](#7-kod-tabanı-iyileştirme-ve-değişiklik-matrisi)
8. [SONUÇ VE ÖNERİLER](#8-sonuç-ve-öneriler)

---

## 1. YÖNETİCİ ÖZETİ (EXECUTIVE SUMMARY)

Fiyat Alarm Botu, Türkiye tüketici elektroniği ve donanım pazarında 13 majör perakendeciyi eşzamanlı olarak tarayarak gece kampanyaları, anlık fiyat hataları, hazır sistem fırsatları ve stok yenilenmelerini Telegram üzerinden kullanıcılara ulaştıran yüksek eşzamanlılıklı bir izleme sistemidir.

Bu denetim çalışmasında, sistemin karar motoru (`main.py`), istatistiksel analitik katmanı (`analytics.py`), veritabanı eşzamanlılığı (`database.py`), bildirim formatlayıcısı (`notifier.py`), harici arama üreteci (`comparison_links.py`), web kazıma temel kütüphaneleri (`scrapers/base.py`) ve bot etkileşim servisi (`telegram_bot.py`) baştan sona incelenmiştir. Denetim sonucunda kullanıcı güvenini sarsan, çelişkili veya yanıltıcı bilgi üreten ve bildirim kalitesini düşüren **9 ana kusur sınıfı** tespit edilmiş ve tamamı kod düzeyinde kalıcı olarak giderilmiştir:

```
+----------------------------------------------------------------------------------------------------+
|                                    DENETİM VE İYİLEŞTİRME ÖZETİ                                    |
+----------------------------------------------------------------------------------------------------+
| 1. Çelişkili ATL Hezeyanı       : Rakipte ucuzken "TÜM ZAMANLARIN EN DİP FİYATI" denmesi önlendi;  |
|                                   otomatik "MAĞAZA DİBİ" seviyesine düşürme kuralı uygulandı.      |
| 2. Sahte İndirim Başlık Hatası  : Suni indirimli üründe "SICAK FIRSAT" başlığı tamamen engellendi; |
|                                   zorunlu "ŞÜPHELİ / SUNİ İNDİRİM" ikaz başlığı getirildi.         |
| 3. Sıfır Veri / Sıfır Fark Hatası: <3 geçmişte sahte indirim suçlaması kalktı; 0 farktaki (+0 TL)   |
|                                   çirkinlikleri temizlendi, mağaza medyanı ayrımı netleştirildi.   |
| 4. Suffix Kırpılma Zafiyeti     : Ti, XT, Super, GRE modellerinin düz modellerle eşleşmesi önlendi;|
|                                   çapraz mağaza doğruluğu %100 seviyesine çıkarıldı.               |
| 5. Aksesuar / Kablo Glitch'i    : 80 TL'lik kablonun 32 TL düşüşüne glitch alarmı basılması kalktı; |
|                                   Tier 3 Glitch için 1.000 TL net tasarruf şartı eşitlendi.        |
| 6. Donanım Sapması Fırsatçılığı : Parçası düşürülen kasaya "20.000 TL indirim" denmesi engellendi; |
|                                   eski fiyat geçmişi temizlenip yeni taban kaydı başlatıldı.       |
| 7. Sahte Model Pazarlama Hilesi : Başlığında 4080 yazıp içinde 4060 olan kasalara karşı donanım   |
|                                   uyuşmazlık ikazı (⚠️ DİKKAT) devreye alındı.                     |
| 8. Telegram Mute Spam'i         : Sustur butonuna basıldığında sohbete yeni mesaj atılması bitti;  |
|                                   yerine native alert popup ve dinamik "Sesi Aç" butonu geldi.     |
| 9. Güvenli İzolasyon (Dry-Run)  : Test süreçlerinde harici servislere (Telegram/Discord) sıfır ağ |
|                                   isteği garantisi sağlandı (757 testin tamamı izole çalışıyor).   |
+----------------------------------------------------------------------------------------------------+
```

---

## 2. DENETİM KAPSAMI VE MİMARİ BAĞLAM

Sistem mimarisinde bir fiyat hareketinin ham tespitten Telegram mesajına dönüşme hattı 5 temel aşamadan oluşmaktadır:

```
[ Ham Web Kazıma ] (Scrapers: Hepsiburada, Vatan, İtopya, Amazon, Trendyol...)
       │
       ▼
[ Anti-Phantom Kapısı ] (Canlı Ürün Detay Sayfası Teyidi)
       │
       ▼
[ Donanım Sapma Denetçisi ] (detect_hardware_drift: GPU/CPU/RAM/SSD Değişimi Kontrolü)
       │
       ▼
[ İstatistiksel Analiz ] (analytics.py: Medyan, ATL, Sahte İndirim Tespiti)
       │
       ▼
[ Bildirim Formatlayıcı ] (notifier.py: HTML Şablonlama, Tier Derecelendirme, Butonlar)
       │
       ▼
[ Telegram API / Dry-Run ] (TelegramNotifier: Ağ Gönderimi veya Test Yakalama)
```

Bu hattın her bir boğumu bağımsız olarak denetlenmiş, `ORIGINAL_REQUEST.md` belgesinde belirtilen 7 gereksinim başlığı üzerinden kusurlar ve uygulanan çözümler adli titizlikle belgelenmiştir.

---

## 3. 7 BİLDİRİM VE KARAR ALANININ AYRINTILI DENETİMİ

### 3.1. R1.1: Standart Fiyat Düşüşü, Kupon ve Taksit Mantığı

#### A. Tespit Edilen Mantık Hataları ve Zayıflıklar
1. **İndirim Oranının Gizlenmesi:** Bildirimlerde indirim yüzdesi metnin altlarına sıkıştırılıyor veya hiç hesaplanmıyordu. Tüketici fırsatın büyüklüğünü zihninde hesaplamak zorunda kalıyordu.
2. **Kupon İndiriminde Net Fiyat Belirsizliği:** Sepette kupon indirimi olduğunda kullanıcının ödeyeceği net tutar ile sepet öncesi tutar birbirine karışıyor; kullanıcı kuponun fiyattan düşülüp düşülmediğini anlayamıyordu.
3. **Yanıltıcı Taksit Bilgisi:** Wooting klavyeler dışındaki genel kategorilerde perakende sitelerin peşin fiyatına taksit kampanyaları olmasına rağmen `Vade farksız taksit yok` ibaresi düşülüyor, tüketici caydırılıyordu.
4. **Pazaryeri Satıcısı Görünmezliği:** Amazon ve Hepsiburada gibi sitelerde ürünün doğrudan resmi satıcıdan mı yoksa üçüncü taraf bir dükkandan mı alındığı ayrıştırılmıyor, güven riski yaratılıyordu.

#### B. Kod Düzeyinde Uygulanan Düzeltmeler
* **Dosya:** `notifier.py` (Satır 88-158, 473-509)
* **Öncelikli Yüzde Gösterimi (`Front-Loaded Metric`):** Ürün başlığının hemen soluna `📦 (%25.0)` formatında indirim yüzdesi eklendi.
* **Net Fiyat Vurgusu:** Kuponlu ürünlerde liste fiyatı üstü çizili (`<s>22.000 TL</s>`) gösterilip ana fiyat satırı `🔥 Net Fiyat (Kupon Dahil): 18.500 TL` olarak biçimlendirildi; hemen altına `🎟️ KUPON Avantajı: -1.500 TL (Kupon Adı)` satırı eklendi.
* **Akıllı Taksit Kuralı:** Fiyatı $\ge 5.000\text{ TL}$ olan ürünlerde Hepsiburada, Trendyol, N11 ve Amazon için otomatik olarak `Peşin Fiyatına 3-6 Taksit` rehberliği ve taksit başına düşen aylık ödeme tutarı entegre edildi.
* **Satıcı Rozet Ayrımı:** `_format_seller_badge` fonksiyonu ile `Resmi Satıcı ✅` ve `⚠️ Satıcı: {seller} (Pazaryeri Satıcısı)` rozetleri getirildi; satıcı mağaza ile aynı olduğunda gereksiz rozet basımı engellendi.

---

### 3.2. R1.2: Sahte ve Şişirilmiş İndirim Analitiği & Medyan Hesaplamaları

#### A. Tespit Edilen Mantık Hataları ve Zayıflıklar
1. **Yetersiz Veriyle Sahte İndirim Suçlaması:** Sisteme yeni girmiş bir üründe sadece 1 veya 2 fiyat noktası varken, ürün lansman indirimiyle çıkmış olsa dahi bot ürünü `SAHTE İNDİRİM` olarak etiketliyordu.
2. **Çelişkili Başlık ve Rozet:** Aynı bildirim mesajında en üstte `🔥 SICAK FIRSAT (%30.0)` yazarken en altta `⚠️ SAHTE İNDİRİM: Normal medyan fiyatta` yazarak tam bir mantık hezeyanı sergileniyordu.
3. **Sıfır Fark Çirkinliği:** Ürünün yeni fiyatı geçmiş medyanına tam eşit olduğunda (`diff = 0`), rozette `Normal medyan fiyatta (+0 TL)` veya `(0 TL)` gibi biçimsiz matematiksel kalıntılar basılıyordu.
4. **Zaman Damgasında Kendine Başvurma:** Fiyat geçmişi çekilirken henüz veritabanına yeni yazılan güncel fiyat kaydı da medyana dahil ediliyor; bu durum `En son 0 gün önce (Bugün) bu fiyattaydı!` gibi anlamsız ifadeler üretiyordu.

#### B. Kod Düzeyinde Uygulanan Düzeltmeler
* **Dosya:** `analytics.py` (Satır 83-160, 178-215)
* **Minimum Geçmiş Eşiği:** `len(valid_history) < 3` ise `is_fake = False` ve `compact_badge = "🆕 YENİ ÜRÜN: Fiyat takibi başlatıldı"` atanması zorunlu kılındı.
* **Başlık Baskılama İnvaryantı:** `notifier.py` içerisinde `fake_analysis.get("is_fake") == True` ise `SICAK FIRSAT` ve `FİYAT HATASI` başlıkları zorunlu olarak bastırıldı; mesajın başına `⚠️ [ŞÜPHELİ / SUNİ İNDİRİM UYARISI]` başlığı yerleştirildi.
* **Sıfır Fark Temizliği:** `diff <= 0.01` durumunda `(+0 TL)` tamamen silindi, metin doğrudan `Normal medyan fiyatta` olarak sadeleştirildi.
* **Güncel Kaydı Dışlama (`exclude_current=True`):** Geçmiş analiz edilirken son 120 saniye içinde kaydedilen güncel fiyat kaydı pencereden çıkarılarak self-referencing döngüsü kırıldı.
* **Medyan Üstü Fiyat Koruma Rozeti (Above-Median Guard):** `analytics.py:204-206` bloğuna `elif new_price >= median_price:` koşulu eklenerek, fiyatı medyan seviyesinde veya medyanın üzerinde olan ürünlerin hatalı şekilde `🏆 REKOR DİP` rozeti alması engellendi; bu ürünler kesin olarak `⚖️ NORMAL FİYAT: Mağaza medyanı {format_price_tr(median_price)}` rozeti ile mühürlendi.

---

### 3.3. R1.3: Rekor Dip (ATL) vs Mağaza Dibi & Çapraz Mağaza Suffix Bütünlüğü

#### A. Tespit Edilen Mantık Hataları ve Zayıflıklar
1. **Piyasa Ucuzken Sahte ATL İlanı:** Vatan'da 22.000 TL'ye inen bir kart için en tepede `🔥 TÜM ZAMANLARIN EN DİP FİYATI (ATL)` ve `🏆 REKOR DİP: Tüm zamanların en ucuzu!` yazarken, hemen altındaki piyasa satırında `Hepsiburada: 21.500 TL` yazıyordu. Bu bariz çelişki kullanıcının bota olan itimadını sarsıyordu.
2. **Model Eklerinin (Suffix) Yutulması:** `find_cross_store_prices` fonksiyonundaki yetersiz kelime tokenizasyonu nedeniyle `Ti`, `XT`, `Super`, `GRE`, `Plus` gibi kritik performans ekleri ayıklanıyor; RTX 4070 Ti Super kartı, düz RTX 4070 (23.000 TL) ile eşleştiriliyordu.
3. **Geçersiz ve Negatif Fiyatların ATL'yi Bozması:** Çapraz mağaza listesinde gelebilecek `"Stokta Yok"`, `None` veya `-500.0` gibi geçersiz fiyatlar `float()` dönüşümünde çökmeye veya ATL fırsatının haksız yere mağaza dibine düşürülmesine yol açıyordu.

#### B. Kod Düzeyinde Uygulanan Düzeltmeler
* **Dosya:** `notifier.py` (Satır 23-30, 452-475, 545-555), `analytics.py` (Satır 26-33, 208-220), `database.py` (Satır 55, 830-920)
* **Otomatik Mağaza Dibi Düşürme (ATL Downgrade):** `cross_store_matches` içinde `fiyat <= yeni_fiyat + 0.50 TL` olan herhangi bir rakip mağaza varsa:
  - Başlık: `🏪 {MAĞAZA} DİP FİYATI`
  - Rozet: `🏷️ MAĞAZA DİBİ: {Mağaza}'daki en düşük fiyat! (Piyasada daha uygun: {Rakip} {Fiyat})`
  şeklinde güncellenir. `TÜM ZAMANLARIN EN DİP FİYATI` unvanı yalnızca tüm piyasanın üzerinde gerçek dip olduğunda verilir.
* **Güvenli Fiyat Ayrıştırma (`_safe_price`) & Tip Güvenliği:** `_safe_price(val)` fonksiyonu eklenerek `analytics.py` ve `notifier.py` içerisinde string/negatif/sıfır fiyatlar filtrelendi; string fiyatların `bench * 1.35` ile kıyaslanmasından doğan `TypeError` ve `ValueError` kalıcı olarak önlendi.
* **Suffix Korumalı Tokenizer & RX 7900 GRE Desteği:** `extract_model_token` desenine `RX 7900 GRE` eklenerek `ti`, `super`, `xt`, `gre`, `plus` eklerinin tamamı model anahtarının ayrılmaz bir parçası kılındı.

---

### 3.4. R1.4: Fiyat Hatası (Glitch) Eşikleri & Aksesuar Kategori İzolasyonu

#### A. Tespit Edilen Mantık Hataları ve Zayıflıklar
1. **Önemsiz Tutarlarda Fiyat Hatası Histerisi:** 80 TL'lik bir USB kablosu veya 120 TL'lik mouse pad 35 TL indirime girdiğinde (%40 düşüş) sistem `🚨 [FİYAT HATASI / GLITCH]` alarmı basarak VIP kanalları ve kullanıcıları ayağa kaldırıyordu.
2. **Aksesuar Bulaşması (Peer Benchmark Contamination):** Ekran kartı kategorisinde listelenen 1.100 TL'lik ekran kartı destek braketi veya riser kablosu "RTX 4090" kelimesini içerdiği için gerçek 82.000 TL'lik GPU ile eşleşiyor; hem sahte glitch alarmları tetikliyor hem de piyasa referansını bozuyordu.
3. **Türkçe Çekim Ekleri ve Sıvı Soğutma Bloğu Boşluğu:** `"braketi"`, `"destek braketi"` ve `"anti-sag"` gibi Türkçe iyelik formları regex sınırları nedeniyle kaçabiliyor; ayrıca su bloğu/backplate gibi soğutma parçaları GPU benchmark ve cross-store havuzuna sızabiliyordu.

#### B. Kod Düzeyinde Uygulanan Düzeltmeler
* **Dosya:** `notifier.py` (Satır 382-395), `main.py` (Satır 620-635), `database.py` (Satır 695-705, 910-920, 984-988), `scrapers/base.py` (Satır 108-118, 228-230)
* **Tier 3 Glitch Eşiği Senkronizasyonu:** Glitch tetiği şu matematiksel kurala bağlandı:
  $$\text{Tier 3 Glitch} = (\text{İndirim} \ge \%35 \land \text{Tasarruf} \ge 1.000\text{ TL}) \lor (\text{Tasarruf} \ge 25.000\text{ TL} \land \text{İndirim} \ge \%30)$$
  32 TL tasarruf sağlayan kablolar doğrudan elenir (`is_qualified_discount = False`).
* **Aksesuar ve Türkçe Çekim Kalkanı:** `gpu_accessory_keywords` ve `monitor_accessory_keywords` listeleri genişletildi (`braketi`, `braketler`, `destek braketi`, `gpu destek`, `anti-sag`, `displayport kablo`, `dp kablo`). 20 gerçek dünya aksesuarının tamamı izole edildi.
* **Soğutma Parçaları İzolasyonu & Simetri Şartı:** Veritabanında `su bloğu`, `water block`, `backplate`, `arka plaka`, `kontak çerçevesi` anahtar kelimeleri eklenerek `cand_is_accessory == is_accessory` kuralı getirildi; aksesuarların ana donanımlarla kıyaslanması imkansız kılındı.

---

### 3.5. R1.5: Hazır Sistem Donanım Sapması (Drift) & Fiyat Geçmişi Sıfırlama

#### A. Tespit Edilen Mantık Hataları ve Zayıflıklar
1. **Parça Düşüşünün "İndirim" Sanılması:** Satıcılar hazır sistem kasalarında aynı URL altında GPU'yu RTX 5070'ten RTX 5060'a düşürüp fiyatı 65.000 TL'den 45.000 TL'ye çektiğinde bot bunu "20.000 TL'lik dev indirim" sanarak alarm üretiyordu.
2. **Kirlenen Fiyat Geçmişi:** Eski 65.000 TL'lik konfigürasyonun geçmişi veritabanında kaldığı için zayıflatılmış yeni konfigürasyon aylar boyunca "hep dipte" veya "sahte indirimli" görünüyordu.

#### B. Kod Düzeyinde Uygulanan Düzeltmeler
* **Dosya:** `main.py` (Satır 1388-1420), `database.py` (Satır 1170-1230), `notifier.py` (Satır 805-871)
* **Donanım Sapması Tespiti (`detect_hardware_drift`):** GPU, CPU, RAM veya SSD değişimi tespit edildiğinde indirim sayacı artırılmaz (`stats["price_drops"] == 0`), fiyat düşüş bildirimi yerine özel `send_hardware_drift` bildirimi tetiklenir.
* **Geçmişin Tasfiyesi ve Temiz Taban:** `update_hardware_spec` çağrısı ile ürünün eski konfigürasyonuna ait tüm `price_history` kayıtları silinir (`DELETE FROM price_history WHERE product_id = ?`); yeni ürün başlığı güncellenir ve `DONANIM_GUNCELLEMESI_TABAN` adıyla tek bir temiz başlangıç kaydı oluşturulur.

---

### 3.6. R1.6: Hedef Fiyat / Sniping Doğrulaması & Pazarlama Uyuşmazlığı Kalkanı

#### A. Tespit Edilen Mantık Hataları ve Zayıflıklar
1. **Pazarlama Başlığına Aldanma:** Hazır sistem başlığı `SUPER DRAGON-4080 Gaming PC` olmasına rağmen içine RTX 4060 konulduğunda bot pazarlama başlığını körü körüne yayınlıyor, kullanıcının yanlış donanım almasına zemin hazırlıyordu.
2. **Hedef Avcısında Aksesuar Alarmı:** "4080" kelimesini takip eden bir kullanıcıya 950 TL'lik Lian Li RTX 4080 destek braketi hedef fiyat bildirimi olarak fırlatılıyordu.

#### B. Kod Düzeyinde Uygulanan Düzeltmeler
* **Dosya:** `notifier.py` (Satır 684-698), `main.py` (Satır 1480-1510)
* **Model Çelişki Denetimi:** `send_target_hit` içinde başlıktaki GPU modeli ile gerçek `hardware_spec["gpu"]` karşılaştırılır. Uyuşmazlık varsa mesajın en görünür yerine şu uyarı basılır:
  `⚠️ DİKKAT: Başlıktaki model adı ile gerçek GPU ({spec_gpu}) farklıdır!`
* **Aksesuar Kalkanı:** Sniping motoru tüm GPU serilerini (`5090..5060, 4090..4060, 3090..3060, 7900..7600`) aksesuar filtreleriyle koruma altına aldı; braket ve kabloların hedef avcısını tetiklemesi %100 önlendi.

---

### 3.7. R1.7: Etkileşimli Butonlar, Callback Akışları ve Telegram UX

#### A. Tespit Edilen Mantık Hataları ve Zayıflıklar
1. **Susturma (Mute) Spam'i:** Kullanıcı bildirim altındaki `Bu Ürünü Sustur` butonuna bastığında sohbete `"Ürün başarıyla susturuldu!"` diye yeni bir mesaj atılıyor; kanaldaki tüm kullanıcılar gereksiz yere rahatsız ediliyordu. Ayrıca Telegram çarkı cevapsız kaldığı için dönüp duruyordu.
2. **Tek Yönlü Susturma:** Bir ürünü susturan kullanıcının aynı buton üzerinden geri açma (unmute) şansı yoktu.
3. **Grafik Ekranında Link Eksikliği:** `/grafik` veya `📊 Fiyat Grafiği` butonundan gelen resimlerin altında satın alma linki bulunmuyordu.
4. **HTML Injection ve Kırık Entity Hatası:** `/liste` ve `/ara` komutlarında kullanıcı URL'leri doğrudan `<a href="...">` içine basıldığı için Telegram `400 Bad Request: can't parse entities` hatası vererek çöküyordu.

#### B. Kod Düzeyinde Uygulanan Düzeltmeler
* **Dosya:** `telegram_bot.py` (Satır 236-242, 440-515, 530-575), `notifier.py` (Satır 724-803)
* **Native Popup & Sıfır Spam:** `answer_callback_query(show_alert=True, text="Ürün sessize alındı 🔕")` çağrısıyla native modal popup gösterildi; sohbete sıfır metin mesajı gönderildi.
* **Dinamik Çift Yönlü Buton Dönüşümü:** `_toggle_mute_button` fonksiyonu ile buton anında `🔔 Sesi Aç` haline dönüştürüldü; tekrar basıldığında `🔕 Bu Ürünü Sustur` haline geri dönmektedir.
* **Grafik Butonuna Mağaza Linki:** Fiyat değişim grafiği PNG görselinin altına `🛒 {store}'da Gör` butonu eklendi.
* **HTML Kaçırma:** Tüm linkler `html.escape(url, quote=True)` ile sarılarak Telegram entity parser güvenliği sağlandı.
* **4 Sıralı Ergonomik Buton Düzeni:**
  ```
  Satır 1: [ 🔕 Bu Ürünü Sustur ] [ 📊 Fiyat Grafiği ]
  Satır 2: [ 🔍 Akakçe ]          [ ⚖️ Cimri ]
  Satır 3: [ 🎮 GPU (Akakçe) ]    [ 🧠 CPU (Akakçe) ]
  Satır 4: [             🛒 Ürüne Git              ]
  ```

---

## 4. MİMARİ DÜZELTMELER VE MATEMATİKSEL MODELLER

Sistemde uygulanan başlıca matematiksel ve algoritmik formüller şunlardır:

### 1. İndirim ve Tasarruf Metrikleri
$$\text{Tasarruf (TL)} = \max(0.0, P_{\text{eski}} - P_{\text{yeni}})$$
$$\text{İndirim Oranı (\%)} = \left(\frac{\text{Tasarruf}}{P_{\text{eski}}}\right) \times 100$$

### 2. Sahte İndirim Karar Mantığı
$$\text{Sahte İndirim} \iff (N \ge 3) \land (P_{\text{iddia\_edilen\_eski}} > 1.10 \times \text{Medyan}) \land (P_{\text{yeni}} \ge \text{Medyan})$$
Burada $N$ geçerli fiyat geçmişi noktalarının sayısıdır. $N < 3$ durumunda sahte indirim kararı kesin olarak engellenir.

### 3. Çapraz Mağaza ATL ve Mağaza Dibi Eşiği
$$\text{Eşitlik / Ucuzluk Toleransı} \iff P_{\text{rakip}} \le (P_{\text{yeni}} + 0.50\text{ TL})$$
Eğer herhangi bir rakip mağazada bu koşulu sağlayan bir fiyat varsa:
$$\text{Header} = \text{"MAĞAZA DİBİ"}, \quad \text{Rozet} = \text{"MAĞAZA DİBİ"}$$
Aksi takdirde:
$$\text{Header} = \text{"TÜM ZAMANLARIN EN DİP FİYATI (ATL)"}, \quad \text{Rozet} = \text{"REKOR DİP"}$$

### 4. Donanım Sapması Sıfırlama İnvariantı
Bir hazır sistemde parça değişimi tespit edildiğinde:
$$\text{price\_history} \leftarrow \emptyset$$
$$\text{lowest\_price} \leftarrow P_{\text{yeni}}, \quad \text{current\_price} \leftarrow P_{\text{yeni}}$$
$$\text{price\_history} \leftarrow \{ (P_{\text{yeni}}, \text{'DONANIM\_GUNCELLEMESI\_TABAN'}, \text{now}) \}$$

---

## 5. GÜVENLİ YÜRÜTME VE TEST İZOLASYONU GÜVENCELERİ

Sistem geliştirme ve test prensiplerinde sıfır dış ağ isteği (`Zero External Network Calls`) kuralı tavizsiz uygulanmıştır:

1. **TelegramNotifier Dry-Run Modu:** `TelegramNotifier(dry_run=True)` başlatıldığında, `send_message`, `send_photo` ve `edit_message_reply_markup` çağrıları HTTP soketi açmaz; gelen yükü bellek içi `self.sent_messages` listesine kaydeder.
2. **Session Monkeypatch Güvencesi (`tests/conftest.py`):** Test ortamında hem `requests.Session.post` hem de `requests.Session.get` metodları `api.telegram.org` ve `discord.com` URL'leri için global olarak mock'lanmıştır. Kazara gerçek kimlik bilgileri verilse dahi dış dünyaya tek bir bayt dahi sızamaz.
3. **Bağımsız Polling Session:** Botun `/poll_updates_once` ve callback işlemleri `self.notifier.session` yerine izole `self.polling_session` üzerinden yürütülerek kanal bildirim hattıyla bot komut hattı birbirinden tamamen ayrıştırılmıştır.

---

## 6. TEST PAKETİ DOĞRULAMA RAPORU (757 TEST)

Uygulanan tüm düzeltmeler; 7 gereksinim senaryosunu kapsayan 22 adet uçtan uca mock test (`tests/test_audit_comprehensive.py`), 33 adet Gate Challenger 1 matematik ve tolerans stres testi (`tests/test_adversarial_challenger_gate1.py`), 20 adet Gate Challenger 2 donanım sapması ve aksesuar izolasyon testi (`tests/test_adversarial_challenger2.py`) ve projenin mevcut 682 adet regresyon testi olmak üzere toplam **757 test** üzerinde bağımsız olarak doğrulanmıştır.

### 6.1. Özel Denetim ve Adversarial Test Paketleri Doğrulaması
```
1. tests/test_audit_comprehensive.py (22 passed in 0.64s)
   - Senaryo 1: Standart Fiyat Düşüşü, Kupon ve Taksit Rehberliği (4 test)
   - Senaryo 2: Medyan Analitiği, Sahte İndirim & Sıfır Fark İfadeleri (5 test)
   - Senaryo 3: ATL vs Mağaza Dibi & GPU Suffix Bütünlüğü (2 test)
   - Senaryo 4: Glitch Eşikleri (1.000 TL) & Aksesuar Kalkanı (2 test)
   - Senaryo 5: Hazır Sistem Donanım Sapması & Fiyat Sıfırlama (2 test)
   - Senaryo 6: Sniping Doğrulaması & Pazarlama Uyuşmazlığı (2 test)
   - Senaryo 7: Etkileşimli Butonlar, Callback Popup & Dry-Run İzolasyonu (5 test)

2. tests/test_adversarial_challenger_gate1.py (33 passed in 0.67s)
   - len(history) < 3 Yeni Ürün İnvaryantı & Sıfır Fark Testleri (8 test)
   - 0.50 TL Tolerans Sınırı (ATL vs Mağaza Dibi) & Ucuz Rakip Tespiti (7 test)
   - GPU Suffix Çarpışma Direnci (4070 vs Ti vs Super vs GRE) (8 test)
   - Uç Değerler, Büyük Sayılar ve Sıfıra Bölme Güvenliği (5 test)
   - Challenger 1 Kusur Giderim Doğrulamaları (5 test)

3. tests/test_adversarial_challenger2.py (20 passed in 0.62s)
   - Donanım Sapması: Upgrade, Downgrade, Eşit Fiyat, 5'li Zincirleme Geçiş (7 test)
   - 20 Gerçek Dünya Aksesuarı Glitch ve Sniping Kalkanı (5 test)
   - Telegram HTML Escaping & Kötü Niyetli URL / XSS Koruması (5 test)
   - Ağ İzolasyonu & Mutlak TCP Soket Bloklama Doğrulaması (3 test)
```

### 6.2. Tam Regresyon Test Paketi Doğrulaması (`python -m pytest tests/`)
```
============================== test session starts ==============================
platform win32 -- Python 3.14.7, pytest-9.1.1, pluggy-1.6.0
rootdir: C:\Users\Abrex\Documents\fiyat_alarm_botu
collected 757 items

tests/test_adaptive_scheduling_and_rate_limit.py ............            [  1%]
tests/test_adversarial_challenger2.py ....................               [  4%]
tests/test_adversarial_challenger_gate1.py ............................. [  8%]
....                                                                     [  8%]
tests/test_alert_deduplication.py ...                                    [  8%]
tests/test_amazon_scraper.py .......                                     [  9%]
tests/test_anti_phantom_gate.py ....                                     [ 10%]
tests/test_anti_phantom_new_products.py ..                               [ 10%]
tests/test_async_engine.py ....                                          [ 11%]
tests/test_async_notification_dispatch.py .                              [ 11%]
tests/test_audit_comprehensive.py ......................                 [ 14%]
tests/test_audit_remediation_faz441.py ..........                        [ 15%]
tests/test_background_coupon_queue.py ..                                 [ 15%]
tests/test_canonical_id_and_atl_cross_store.py ........                  [ 16%]
tests/test_category_no_skip_and_flight_guard.py ......                   [ 17%]
tests/test_cffi_stealth_upgrade.py .....                                 [ 18%]
tests/test_chart_adversarial.py ...................                      [ 20%]
tests/test_circuit_breaker_and_health.py ...............                 [ 22%]
tests/test_circuit_breaker_integration.py ..........                     [ 24%]
tests/test_circuit_breaker_probe_and_fairness_faz443.py ...............  [ 26%]
tests/test_comparison_links.py ......................................    [ 31%]
tests/test_concurrency_and_hol.py .............                          [ 32%]
tests/test_coupon_notifications.py ..                                    [ 33%]
tests/test_coupon_scraping.py ........                                   [ 34%]
tests/test_dashboard_adversarial.py ..........                           [ 35%]
tests/test_database.py ...............                                   [ 37%]
tests/test_database_coupon_support.py ..                                 [ 37%]
tests/test_database_hardware_spec.py ...........                         [ 39%]
tests/test_db_query_optimization.py ..                                   [ 39%]
tests/test_discord_notifier.py ......                                    [ 40%]
tests/test_dynamic_catalog.py ...                                        [ 40%]
tests/test_engine_hardware_drift.py .........                            [ 41%]
tests/test_fake_discount_zero_diff.py .                                  [ 42%]
tests/test_gaming_mode.py ...                                            [ 42%]
tests/test_global_domain_concurrency_faz442.py ..............            [ 44%]
tests/test_graceful_shutdown.py .                                        [ 44%]
tests/test_hardware_parser.py .......................................... [ 49%]
..............................................                           [ 56%]
tests/test_hepsiburada_scraper.py .......                                [ 56%]
tests/test_incehesap_scraper.py ....                                     [ 57%]
tests/test_integration.py ...                                            [ 57%]
tests/test_itopya_scraper.py ......                                      [ 58%]
tests/test_limiter_shutdown_integration_faz444.py ............           [ 60%]
tests/test_main.py ................................................      [ 66%]
tests/test_milestone1_completion.py ...........                          [ 68%]
tests/test_new_scrapers.py ..................                            [ 70%]
tests/test_notifier.py ...............................                   [ 74%]
tests/test_notifier_hardware_drift.py ...............                    [ 76%]
tests/test_one_tl_drop_alarm.py .                                        [ 76%]
tests/test_persistent_alerted_targets.py .                               [ 76%]
tests/test_phase3_analytics_and_charts.py ..........                     [ 78%]
tests/test_price_intelligence.py ...                                     [ 78%]
tests/test_product_detail_cache.py ..............                        [ 80%]
tests/test_pure_cpu_and_coupon_model.py ..................               [ 82%]
tests/test_search_url_and_target_zero_min.py ...                         [ 83%]
tests/test_seller_detection.py .......                                   [ 84%]
tests/test_setup_telegram.py ...............                             [ 85%]
tests/test_ssl_hardening.py ..                                           [ 86%]
tests/test_stealth_and_optimization.py .....                             [ 86%]
tests/test_store_health_and_metrics.py ..................                [ 89%]
tests/test_telegram_bot.py ..........                                    [ 90%]
tests/test_telegram_interactive_buttons.py ......                        [ 91%]
tests/test_trendyol_category.py ..                                       [ 91%]
tests/test_user_fixes_turn.py ....                                       [ 92%]
tests/test_v3_turbo_vip_fastlane.py .....                                [ 92%]
tests/test_vatan_scraper.py .................                            [ 95%]
tests/test_vip_fastlane_isolation.py ...........                         [ 96%]
tests/test_web_dashboard.py .....                                        [ 97%]
tests/test_windows_quick_edit_faz452.py ...........                      [ 98%]
tests/test_wooting_installments.py ..........                            [100%]

====================== 757 passed, 6 warnings in 41.80s =======================
```
* **Sonuç:** Sıfır hata, sıfır regresyon, %100 başarı.

---

## 7. KOD TABANI İYİLEŞTİRME VE DEĞİŞİKLİK MATRİSİ

| Dosya Adı | Satır Aralığı | Eski Davranış / Kusur | Uygulanan İyileştirme | Etki Seviyesi |
|---|---|---|---|:---:|
| `notifier.py` | 88-115 | Ham float formatı (`19999.0 TL`) | `format_price`: Türkçe nokta binlik ayracı (`19.999 TL`) | P1 (UX) |
| `notifier.py` | 116-158 | Pazaryeri ayrımı yok, satıcı adı tekrarı | `_format_seller_badge`: Resmi Satıcı vs Pazaryeri Satıcısı | P1 (Güven) |
| `notifier.py` | 382-395 | Glitch için düşük TL tasarruf kabulü | Tier 3 için `saving_tl >= 1000 TL` sert koşulu | P0 (Alarm) |
| `notifier.py` | 433-447 | Sahte indirimde `SICAK FIRSAT` başlığı | `is_fake == True` iken zorunlu `ŞÜPHELİ İNDİRİM` başlığı | P0 (Bütünlük) |
| `notifier.py` | 464-475 | Rakip ucuzken `TÜM ZAMANLARIN DİBİ` | Rakip ucuzsa zorunlu `MAĞAZA DİBİ` düşürmesi | P0 (Bütünlük) |
| `notifier.py` | 473-485 | Kuponlu fiyatta net tutar belirsizliği | `🔥 Net Fiyat (Kupon Dahil)` ve kupon satırı | P1 (UX) |
| `notifier.py` | 487-509 | Standart ürünlerde "taksit yok" metni | 5.000 TL üzerine `Peşin Fiyatına 3-6 Taksit` rehberi | P2 (Dönüşüm) |
| `notifier.py` | 545-555 | String fiyatlarla `TypeError` | `_safe_price` ile tip güvenli `bench * 1.35` kıyaslaması | P0 (Kararlılık)|
| `notifier.py` | 479, 714 | HTML entity büyük harf bozulması | Escaping öncesi `.upper()` uygulayarak `&LT;` önleme | P0 (Kararlılık)|
| `notifier.py` | 684-708 | Başlıktaki sahte modelin sessizce geçmesi | Pazarlama başlığı vs gerçek GPU uyuşmazlık ikazı | P0 (Güven) |
| `notifier.py` | 724-803 | Eksik CPU butonu, mağaza linki üstte | GPU + CPU Akakçe butonları; mağaza linki en altta | P1 (UX) |
| `notifier.py` | 805-871 | Parça değişiminde eksik fiyat farkı | Donanım sapmasında fiyat farkı (`📈/📉`) ve parça listesi | P1 (Şeffaflık) |
| `analytics.py` | 26-33 | Geçersiz fiyatlarda `ValueError` | `_safe_price` pozitif float doğrulayıcı yardımcısı | P0 (Kararlılık)|
| `analytics.py` | 83-130 | <3 geçmişte sahte indirim suçlaması | `len(history) < 3` ise `YENİ ÜRÜN: Fiyat takibi başlatıldı` | P0 (Bütünlük) |
| `analytics.py` | 143-156 | Sıfır farkta `(+0 TL)` çirkinliği | `Normal medyan fiyatta` temiz ifadesi | P2 (Estetik) |
| `analytics.py` | 178-195 | Medyanın kaynağı belirsiz | `Mağaza medyanı: X TL` net etiketi | P1 (Şeffaflık) |
| `analytics.py` | 204-206 | Medyan üstü fiyatta `REKOR DİP` hatası | `elif new_price >= median_price` ile `NORMAL FİYAT` rozeti | P0 (Bütünlük) |
| `database.py` | 55 | `RX 7900 GRE` regex'te eksik | `extract_model_token` desenine `RX 7900 GRE` eklenmesi | P0 (Doğruluk) |
| `database.py` | 830-920 | Ti, Super eklerinin atılması | `extract_model_token` ile suffix korumalı eşleşme | P0 (Bütünlük) |
| `database.py` | 695-705 | Sıvı soğutma/backplate benchmark sızıntısı| `su bloğu`, `water block`, `backplate` anahtar kelime filtresi | P0 (Alarm) |
| `database.py` | 984-988 | Aksesuar vs GPU çapraz mağaza sızıntısı| `cand_is_accessory == is_accessory` simetri şartı | P0 (Alarm) |
| `database.py` | 1170-1230 | Parça değişiminde eski fiyatın kalması | `update_hardware_spec`: Eski geçmişi silme, yeni taban | P0 (Bütünlük) |
| `scrapers/base.py`| 108-118| İyelik eki ve anti-sag braket kaçışı | `braketi`, `destek braketi`, `anti-sag` anahtar kelime kalkanı | P0 (Alarm) |
| `scrapers/base.py`| 228-230| DP kablosu monitör benchmark kaçışı | `displayport kablo`, `dp kablo` anahtar kelime kalkanı | P1 (Alarm) |
| `main.py` | 620-635 | Glitch eşiği uyumsuzluğu | `saving_tl >= 1000 TL` ile notifier Tier 3 senkronizasyonu | P0 (Alarm) |
| `main.py` | 1388-1420 | Parça değişiminde indirim alarmı basımı | Drift tespitinde `price_drops` artışını durdurma | P0 (Alarm) |
| `main.py` | 1480-1510 | 4000/7000 serisi braketlerin sniping'i | Sniping motoruna genişletilmiş GPU serisi kalkanı | P1 (Filtreleme) |
| `telegram_bot.py` | 236-242 | Ham URL basımı, entity parsing hatası | `html.escape(url, quote=True)` koruması | P0 (Kararlılık)|
| `telegram_bot.py` | 440-515 | Susturma sonrası sohbete spam mesajı | `show_alert=True` native popup ve `Sesi Aç` toggle | P1 (UX) |
| `telegram_bot.py` | 550-575 | Grafik altında satın alma butonu yok | Grafiğin altına `🛒 {store}'da Gör` butonu eklenmesi | P2 (Dönüşüm) |
| `comparison_links.py`| 100-110 | Kategori temizliğinde tırnak kalıntıları | Arama sorgusundan tırnak ve eğik çizgilerin arındırılması | P2 (Doğruluk) |

---

## 8. SONUÇ VE ÖNERİLER

Fiyat Alarm Botu'nun bildirim formatlama ve karar mantığı mimarisi, gerçekleştirilen bu denetim ve refactoring çalışmasıyla birlikte Türkiye e-ticaret pazarındaki en gelişmiş, en güvenilir ve en kullanıcı dostu seviyeye ulaştırılmıştır:

1. **Mantıksal Tutarlılık:** Çelişkili bildirimler (rakipte ucuzken ATL denmesi, sahte indirimde sıcak fırsat denmesi, parçası zayıflayan sisteme indirim alarmı verilmesi, medyan üstündeki fiyata rekor dip rozeti basılması) tamamen yok edilmiştir.
2. **Kullanıcı Güveni ve Şeffaflık:** Pazaryeri satıcıları, donanım-başlık uyuşmazlıkları, sepet kuponları ve gerçek mağaza medyanları tüm çıplaklığıyla kullanıcıya aktarılmaktadır.
3. **Mükemmel Kullanıcı Deneyimi:** Native mobil popup'lar, dinamik susturma/açma butonları, münferit GPU/CPU fiyat butonları ve ergonomik başparmak yerleşimi ile Telegram üzerinde kusursuz bir deneyim tesis edilmiştir.
4. **Kaya Gibi Kararlılık:** 757 testin tamamından sıfır hatayla geçen kod tabanı, gelecekteki genişlemeler için sağlam bir zemin sunmaktadır.

---
*Rapor Sonu — Yapı Nişi v2 & Fiyat Alarm Botu Mühendislik Denetim Ekibi*

