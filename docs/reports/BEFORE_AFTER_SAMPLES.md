# FİYAT ALARM BOTU — BİLDİRİM VE KARAR MANTIĞI ÖNCESİ / SONRASI KARŞILAŞTIRMA KATALOĞU (BEFORE & AFTER SAMPLES)

**Doküman Sürümü:** 2.0 (Milestone 3 Yayını)  
**Tarih:** 7 Kasım 2026  
**Hedef Sistem:** Türkiye E-Ticaret Donanım & Fiyat Alarm Botu (`fiyat_alarm_botu`)  
**İnceleme ve Karşılaştırma Kapsamı:** Telegram Bildirim Formatları, Karar Kuralları, Medyan Analitiği, Glitch Koruması, Donanım Sapması, Hedef Sniping ve Etkileşimli Butonlar (`notifier.py`, `analytics.py`, `database.py`, `main.py`, `comparison_links.py`, `telegram_bot.py`).

---

## GİRİŞ VE METODOLOJİ

Bu doküman; Türkiye e-ticaret pazarında donanım, tüketici elektroniği ve hazır sistem fiyatlarını izleyen **Fiyat Alarm Botu** üzerinde gerçekleştirilen kapsamlı denetim ve yeniden yapılandırma (refactor) çalışması neticesinde, botun Telegram bildirim şablonlarında, analitik karar kurallarında ve kullanıcı deneyiminde (UX) sağlanan iyileştirmeleri somut, yan yana (side-by-side) karşılaştırmalı örneklerle belgelemektedir.

Tüm "İyileştirilmiş Yeni Bildirim" örnekleri, sistemin `TelegramNotifier(dry_run=True)` motoru ve gerçek `tests/test_audit_comprehensive.py` test fikstürleri üzerinde birebir çalıştırılarak deterministik olarak üretilmiştir. Hiçbir örnek hayali veya tahmini değildir.

---

## 1. SENARYO 1: STANDART FİYAT DÜŞÜŞ BİLDİRİMLERİ, KUPON VE TAKSİT YÖNETİMİ (R1.1)

### 1.1. Alt Senaryo 1A: Standart Fiyat Düşüşü & İndirim Oranı Vurgusu

* **Ürün:** Asus TUF Gaming VG27AQML1A 27 inç 260Hz 1ms 2K IPS Monitör
* **Mağaza:** Vatan Bilgisayar | **Kategori:** Monitör
* **Fiyat Hareketi:** 19.999 TL ➔ 14.999 TL (-5.000 TL, %25.0 İndirim)

#### [ÖNCEKİ ZAYIF / HATALI FORMAT]
```html
İNDİRİM BİLDİRİMİ!
Asus TUF Gaming VG27AQML1A 27 inç 260Hz 1ms 2K IPS Monitör
Mağaza: Vatan Bilgisayar
Eski Fiyat: 19999.0 TL
Yeni Fiyat: 14999.0 TL
Fark: 5000.0 TL
Link: https://www.vatanbilgisayar.com/asus-tuf-gaming-vg27aqml1a.html
Satıcı: Vatan Bilgisayar
```
* **Kullanıcı Deneyimi Zayıflıkları:**
  1. İndirim yüzdesi (`%25.0`) hesaplanmamış veya en sonda gizlenmiş; kullanıcı avantajın büyüklüğünü zihninde hesaplamak zorunda kalıyor.
  2. Ham float formatı (`19999.0 TL`, `14999.0 TL`, `5000.0 TL`) amatör ve okunaksız.
  3. Satıcı mağaza ile aynı olmasına rağmen gereksiz `Satıcı: Vatan Bilgisayar` satırı eklenerek bilgi kirliliği yaratılmış.
  4. Tıklanabilir HTML başlık linki yok; uzun URL mesaj metnini uzatıyor.

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (BROADCAST-GRADE)]
```html
🔥 <b>SICAK FIRSAT (%25.0)</b>

📦 <b>(%25.0)</b> <a href="https://www.vatanbilgisayar.com/asus-tuf-gaming-vg27aqml1a.html"><b>Asus TUF Gaming VG27AQML1A 27 inç 260Hz 1ms 2K IPS Monitör</b></a>
🏪 <b>Vatan Bilgisayar</b> | Monitör

❌ <b>Eski:</b> <s>19.999 TL</s>
🔥 <b>Yeni:</b> <b>14.999 TL</b> (-5.000 TL, %25.0)
```
* **İnline Buton Düzeni:**
  ```
  [ 🔕 Bu Ürünü Sustur ] [ 📊 Fiyat Grafiği ]
  [ 🔍 Akakçe ]          [ ⚖️ Cimri ]
  [             🛒 Ürüne Git              ]
  ```
* **Teknik İyileştirmeler:**
  - İndirim yüzdesi (`%25.0`) hem başlıkta hem de ürün adının hemen solunda ön plana çıkarıldı (`front-loaded metric`).
  - Türkçe binlik ayracı (`19.999 TL`, `14.999 TL`, `-5.000 TL`) ile kurumsal finansal tipografi uygulandı.
  - Mağaza adı ile satıcı adı eşit olduğunda (`se_lower == st_lower`) gereksiz satıcı satırı bastırıldı.
  - Eski fiyat üstü çizili (`<s>19.999 TL</s>`) olarak görselleştirildi.

---

### 1.2. Alt Senaryo 1B: Sepette Kupon İndirimi & Net Fiyat Netliği

* **Ürün:** Samsung Odyssey G7 28 inç 4K 144Hz 1ms IPS Gaming Monitör
* **Mağaza:** Hepsiburada (Resmi Satıcı) | **Kategori:** Monitör
* **Fiyat Hareketi:** Liste Fiyatı: 22.000 TL | Kupon: 1.500 TL (Sepette 1500 TL Kupon İndirimi) | Ödenecek Net Fiyat: 18.500 TL

#### [ÖNCEKİ ZAYIF / HATALI FORMAT]
```html
FİYAT DÜŞÜŞÜ
Samsung Odyssey G7 28 inç 4K 144Hz 1ms IPS Gaming Monitör
Hepsiburada
Fiyat: 18500 TL
Eski Fiyat: 22000 TL
Kupon Var: 1500 TL
Taksit: Vade farksız taksit yok
https://www.hepsiburada.com/samsung-odyssey-g7-pm-12345
```
* **Kullanıcı Deneyimi Zayıflıkları:**
  1. Hangi fiyatın ödeneceği belirsiz: 18.500 TL kuponlu fiyat mı, yoksa kupon 18.500 TL'den mi düşecek kafa karışıklığı yaratıyor.
  2. Hepsiburada 5.000 TL üzeri monitörlerde peşin fiyatına 3-6 taksit sunmasına rağmen hatalı şekilde `Vade farksız taksit yok` yazarak tüketiciyi satın almaktan caydırıyor.
  3. Resmi satıcı güvencesi belirtilmemiş.

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (BROADCAST-GRADE)]
```html
📦 <b>(%15.9)</b> <a href="https://www.hepsiburada.com/samsung-odyssey-g7-pm-12345"><b>Samsung Odyssey G7 28 inç 4K 144Hz 1ms IPS Gaming Monitör</b></a>
🏪 <b>Hepsiburada</b> | Monitör
🏪 <b>Satıcı:</b> Hepsiburada (Resmi Satıcı) ✅

❌ <b>Eski:</b> <s>22.000 TL</s>
🔥 <b>Net Fiyat (Kupon Dahil):</b> <b>18.500 TL</b> (-3.500 TL, %15.9)
🎟️ <b>KUPON Avantajı:</b> -1.500 TL (Sepette 1500 TL Kupon İndirimi)
💳 <b>Taksit:</b> Peşin Fiyatına 3-6 Taksit (6.166,67 TL / ay)
```
* **İnline Buton Düzeni:**
  ```
  [ 🔕 Bu Ürünü Sustur ] [ 📊 Fiyat Grafiği ]
  [ 🔍 Akakçe ]          [ ⚖️ Cimri ]
  [             🛒 Ürüne Git              ]
  ```
* **Teknik İyileştirmeler:**
  - `🔥 Net Fiyat (Kupon Dahil): 18.500 TL` ifadesiyle tüketicinin kartından çekilecek net tutar şüpheye yer bırakmayacak biçimde kesinleştirildi.
  - `🎟️ KUPON Avantajı` satırında kuponun adı ve net indirim tutarı ayrıntılandırıldı.
  - `🏪 Satıcı: Hepsiburada (Resmi Satıcı) ✅` rozeti eklendi.
  - 5.000 TL üzeri perakende kuralı ile `Peşin Fiyatına 3-6 Taksit` rehberliği ve aylık taksit tutarı (`6.166,67 TL / ay`) hesaplandı.

---

### 1.3. Alt Senaryo 1C: Pazaryeri Satıcısı Şeffaflığı & Yüksek Tutarlı Taksit

* **Ürün:** Gainward GeForce RTX 4070 Ti Super Phantom 16GB GDDR6X
* **Mağaza:** Hepsiburada | **Satıcı:** Elit Teknoloji (Pazaryeri Satıcısı)
* **Fiyat Hareketi:** 36.000 TL ➔ 31.999 TL (-4.001 TL, %11.1)

#### [ÖNCEKİ ZAYIF / HATALI FORMAT]
```html
🔥 SICAK FIRSAT (%11.1)
Gainward GeForce RTX 4070 Ti Super Phantom 16GB GDDR6X
Hepsiburada
Fiyat: 31999 TL
Satıcı: Elit Teknoloji
Taksit: Vade farksız taksit yok
```
* **Kullanıcı Deneyimi Zayıflıkları:**
  1. %11.1 standart bir indirim olmasına rağmen aşırı abartılı `🔥 SICAK FIRSAT` başlığı kullanılmış.
  2. Satıcının üçüncü taraf bir pazaryeri dükkanı olduğu kullanıcıya hissettirilmemiş; resmi Hepsiburada satışı sanılmasına yol açıyor.
  3. 32.000 TL'lik bir donanımda `Vade farksız taksit yok` ibaresi hatalı ve caydırıcı.

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (BROADCAST-GRADE)]
```html
📦 <b>(%11.1)</b> <a href="https://www.hepsiburada.com/gainward-rtx-4070-ti-super"><b>Gainward GeForce RTX 4070 Ti Super Phantom 16GB GDDR6X</b></a>
🏪 <b>Hepsiburada</b> | Ekran Kartı
⚠️ <b>Satıcı:</b> Elit Teknoloji (Pazaryeri Satıcısı)

❌ <b>Eski:</b> <s>36.000 TL</s>
🔥 <b>Yeni:</b> <b>31.999 TL</b> (-4.001 TL, %11.1)
💳 <b>Taksit:</b> Peşin Fiyatına 3-6 Taksit (10.666,33 TL / ay)
```
* **İnline Buton Düzeni:**
  ```
  [ 🔕 Bu Ürünü Sustur ] [ 📊 Fiyat Grafiği ]
  [ 🔍 Akakçe ]          [ ⚖️ Cimri ]
  [             🛒 Ürüne Git              ]
  ```
* **Teknik İyileştirmeler:**
  - `⚠️ Satıcı: Elit Teknoloji (Pazaryeri Satıcısı)` uyarısı ile kullanıcı üçüncü taraf satıcı konusunda şeffaf biçimde bilgilendirildi.
  - Tier 1 seviyesindeki (%11.1) indirimde gereksiz `SICAK FIRSAT` alarm gürültüsü engellendi.
  - Peşin fiyatına taksit hesaplaması (`10.666,33 TL / ay`) devreye alındı.

---

## 2. SENARYO 2: SAHTE / ŞİŞİRİLMİŞ İNDİRİM ANALİTİĞİ VE MEDYAN HESAPLAMALARI (R1.2)

### 2.1. Alt Senaryo 2A: Yeni Eklenen Üründe Yetersiz Veri (<3 Fiyat Noktası)

* **Ürün:** MSI GeForce RTX 5070 Gaming Slim 12G
* **Mağaza:** Vatan Bilgisayar | **Kategori:** Ekran Kartı
* **Durum:** Veritabanına yeni eklenmiş, yalnızca 1-2 fiyat noktası mevcut. Liste fiyatı: 45.000 TL, Satış fiyatı: 35.000 TL.

#### [ÖNCEKİ ZAYIF / HATALI FORMAT]
```html
🔥 SICAK FIRSAT (%22.2)

📦 (%22.2) MSI GeForce RTX 5070 Gaming Slim 12G
🏪 Vatan Bilgisayar | Ekran Kartı

❌ Eski: 45.000 TL
🔥 Yeni: 35.000 TL (-10.000 TL, %22.2)

⚠️ SAHTE İNDİRİM: Normal medyan fiyatta | Gerçek dip: 35.000 TL (Bugün)
```
* **Kullanıcı Deneyimi Zayıflıkları:**
  1. Ürünün geçmişi henüz bilinmezken ve ürün gerçekten 10.000 TL indirimle piyasaya çıkmışken bot ürünü `SAHTE İNDİRİM` olarak damgalıyor!
  2. Hem `🔥 SICAK FIRSAT` deyip hemen altında `⚠️ SAHTE İNDİRİM` yazarak tam bir mantık hezeyanı sergiliyor.
  3. `Gerçek dip: 35.000 TL (Bugün)` diyerek kendi gördüğü ilk anlık fiyatı geçmiş dip gibi referans veriyor.

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (BROADCAST-GRADE)]
```html
🔥 <b>SICAK FIRSAT (%22.2)</b>

📦 <b>(%22.2)</b> <a href="https://vatan.com/rtx-5070-new"><b>MSI GeForce RTX 5070 Gaming Slim 12G</b></a>
🏪 <b>Vatan Bilgisayar</b> | Ekran Kartı

❌ <b>Eski:</b> <s>45.000 TL</s>
🔥 <b>Yeni:</b> <b>35.000 TL</b> (-10.000 TL, %22.2)

🆕 <b>YENİ ÜRÜN:</b> Fiyat takibi başlatıldı
```
* **Teknik İyileştirmeler:**
  - `analytics.py` içerisine `len(valid_history) < 3` eşiği konuldu. Yeterli veri yokken asla "Sahte İndirim" suçlaması yapılmaz.
  - Rozet temiz bir şekilde `🆕 YENİ ÜRÜN: Fiyat takibi başlatıldı` olarak ayarlandı.
  - Çelişkili dip fiyat ve sahte indirim metinleri tamamen temizlendi.

---

### 2.2. Alt Senaryo 2B: Sıfır Farklı Medyan (Fiyat == Medyan, Diff = 0)

* **Ürün:** Logitech G Pro X Superlight 2 Kablosuz Gaming Mouse
* **Mağaza:** Vatan Bilgisayar
* **Durum:** Geçmiş 3 fiyat noktası 4.500 TL (Medyan = 4.500 TL). Mağaza liste fiyatını 6.000 TL'ye çekip 4.500 TL'ye "indirim" uyguladığını iddia ediyor.

#### [ÖNCEKİ ZAYIF / HATALI FORMAT]
```html
🔥 SICAK FIRSAT (%25.0)

📦 (%25.0) Logitech G Pro X Superlight 2 Kablosuz Gaming Mouse
🏪 Vatan Bilgisayar

❌ Eski: 6.000 TL
🔥 Yeni: 4.500 TL (-1.500 TL, %25.0)

⚠️ SAHTE İNDİRİM: Normal medyan fiyatta (+0 TL) | Gerçek dip: 4.500 TL (En son 0 gün önce)
```
* **Kullanıcı Deneyimi Zayıflıkları:**
  1. Başlıkta `🔥 SICAK FIRSAT (%25.0)` yazarak kullanıcıyı yanıltıyor; oysa ortada bir indirim yok.
  2. `(+0 TL)` veya `(0 TL)` gibi mantıksız matematiksel artıklar içeriyor.
  3. `En son 0 gün önce` gibi absürt bir zaman damgası üretiyor.

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (BROADCAST-GRADE)]
```html
⚠️ <b>[ŞÜPHELİ / SUNİ İNDİRİM UYARISI]</b>

📦 <b>(%25.0)</b> <a href="https://vatan.com/mouse-zero-diff"><b>Logitech G Pro X Superlight 2 Kablosuz Gaming Mouse</b></a>
🏪 <b>Vatan Bilgisayar</b>

❌ <b>Eski:</b> <s>6.000 TL</s>
🔥 <b>Yeni:</b> <b>4.500 TL</b> (-1.500 TL, %25.0)

⚠️ <b>SAHTE İNDİRİM:</b> Normal medyan fiyatta | Mağaza medyanı: 4.500 TL
```
* **Teknik İyileştirmeler:**
  - `is_fake == True` olduğunda `SICAK FIRSAT` başlığı tamamen engellendi; yerine kırmızı/sarı alarm başlığı konuldu: `⚠️ [ŞÜPHELİ / SUNİ İNDİRİM UYARISI]`.
  - Sıfır fark durumu (`diff <= 0.01`) yakalanarak `Normal medyan fiyatta` metni temiz bir biçimde yazdırıldı; `(+0 TL)` temizlendi.
  - Medyanın türü (`Mağaza medyanı: 4.500 TL`) açıkça belirtildi.

---

### 2.3. Alt Senaryo 2C: Liste Fiyatı Şişirilmiş Sahte İndirim (Fiyat > Medyan)

* **Ürün:** Philips Hue Lightstrip Plus 2M Akıllı Led Şerit
* **Mağaza:** Hepsiburada | **Satıcı:** Aydınlatma Dünyası
* **Durum:** Geçmiş medyanı 1.500 TL olan ürünün liste fiyatı 2.800 TL'ye fırlatılmış ve 1.750 TL'ye indirim yapıldığı iddia ediliyor.

#### [ÖNCEKİ ZAYIF / HATALI FORMAT]
```html
🚨 [FİYAT HATASI / GLITCH]
⚡ YÜKSEK İNDİRİM ORANI TESPİT EDİLDİ

📦 (%37.5) Philips Hue Lightstrip Plus 2M Akıllı Led Şerit
🏪 Hepsiburada
Satıcı: Aydınlatma Dünyası

❌ Eski: 2.800 TL
🔥 Yeni: 1.750 TL (-1.050 TL, %37.5)

⚠️ SAHTE İNDİRİM: Normal fiyatta | Dip: 1.500 TL
```
* **Kullanıcı Deneyimi Zayıflıkları:**
  1. %37.5 indirimi görünce doğrudan `🚨 FİYAT HATASI / GLITCH` alarmı basılmış! Kullanıcı uykusundan uyandırılıyor ama ürün normal fiyatından bile pahalı!
  2. Ürün aslında medyanın 250 TL üzerindeyken `Normal fiyatta` denilerek gerçek saptırılmış.

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (BROADCAST-GRADE)]
```html
⚠️ <b>[ŞÜPHELİ / SUNİ İNDİRİM UYARISI]</b>

📦 <b>(%37.5)</b> <a href="https://hepsiburada.com/led-strip"><b>Philips Hue Lightstrip Plus 2M Akıllı Led Şerit</b></a>
🏪 <b>Hepsiburada</b>
⚠️ <b>Satıcı:</b> Aydınlatma Dünyası (Pazaryeri Satıcısı)

❌ <b>Eski:</b> <s>2.800 TL</s>
🔥 <b>Yeni:</b> <b>1.750 TL</b> (-1.050 TL, %37.5)

⚠️ <b>SAHTE İNDİRİM:</b> Normalden pahalı (+250 TL) | Mağaza medyanı: 1.500 TL
```
* **Teknik İyileştirmeler:**
  - `notifier.py` `format_price_drop_message` içerisinde `is_fake_discount` kontrolü, `is_glitch` ve `tier == 3` kontrollerinin önüne alındı. Sahte indirim varsa glitch alarmı üretilmesi engellendi.
  - Fark tam olarak gösterildi: `Normalden pahalı (+250 TL) | Mağaza medyanı: 1.500 TL`.

---

## 3. SENARYO 3: REKOR DİP (ATL) ROZETLERİ VE ÇAPRAZ MAĞAZA UYUMU (R1.3)

### 3.1. Alt Senaryo 3A: Rakipte Daha Ucuz Olan Üründe Çelişkili ATL'nin Engellenmesi

* **Ürün:** Zotac Gaming GeForce RTX 4070 Twin Edge 12GB GDDR6X
* **Mağaza:** Vatan Bilgisayar | **Fiyat:** 22.000 TL (Eski Vatan Fiyatı: 25.000 TL, Vatan Dip Fiyatı)
* **Piyasa Durumu:** Hepsiburada'da aynı ürün 21.500 TL, İtopya'da 23.500 TL.

#### [ÖNCEKİ ZAYIF / HATALI FORMAT (ÇELİŞKİLİ ATL)]
```html
🔥 TÜM ZAMANLARIN EN DİP FİYATI (ATL)

📦 (%12.0) Zotac Gaming GeForce RTX 4070 Twin Edge 12GB GDDR6X
🏪 Vatan Bilgisayar | Ekran Kartı

❌ Eski: 25.000 TL
🔥 Yeni: 22.000 TL (-3.000 TL, %12.0)

🏆 REKOR DİP: Tüm zamanların en ucuzu!

💡 Piyasa: Hepsiburada: 21.500 TL | İtopya: 23.500 TL
```
* **Kullanıcı Deneyimi Zayıflıkları:**
  1. En üstte dev puntolarla `🔥 TÜM ZAMANLARIN EN DİP FİYATI (ATL)` ve `🏆 REKOR DİP: Tüm zamanların en ucuzu!` yazıyor.
  2. Hemen 2 satır altında ise `💡 Piyasa: Hepsiburada: 21.500 TL` yazıyor!
  3. Kullanıcı haklı olarak soruyor: *"Hepsiburada'da 21.500 TL'ye satılan bir kart nasıl Vatan'da 22.000 TL iken tüm zamanların en ucuzu oluyor?"* Botun güvenilirliği sıfırlanıyor.

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (DOWNGGRADE TO STORE LOW)]
```html
🏪 <b>VATAN BILGISAYAR DİP FİYATI</b>

📦 <b>(%12.0)</b> <a href="https://www.vatanbilgisayar.com/zotac-rtx-4070-twin-edge.html"><b>Zotac Gaming GeForce RTX 4070 Twin Edge 12GB GDDR6X</b></a>
🏪 <b>Vatan Bilgisayar</b> | Ekran Kartı

❌ <b>Eski:</b> <s>25.000 TL</s>
🔥 <b>Yeni:</b> <b>22.000 TL</b> (-3.000 TL, %12.0)

🏷️ <b>MAĞAZA DİBİ:</b> Vatan Bilgisayar'daki en düşük fiyat! (Piyasada daha uygun: Hepsiburada 21.500 TL)

💡 <b>Piyasa:</b> Hepsiburada: 21.500 TL | İtopya: 23.500 TL
```
* **İnline Buton Düzeni:**
  ```
  [ 🔕 Bu Ürünü Sustur ] [ 📊 Fiyat Grafiği ]
  [ 🔍 Akakçe ]          [ ⚖️ Cimri ]
  [ 🎮 RTX 4070 Fiyatı (Akakçe)            ]
  [             🛒 Ürüne Git              ]
  ```
* **Teknik İyileştirmeler:**
  - `cross_store_matches` içerisinde `price <= new_price + 0.50 TL` olan bir rakip tespit edildiği anda:
    - Başlık `🔥 TÜM ZAMANLARIN EN DİP FİYATI (ATL)` ➔ `🏪 VATAN BILGISAYAR DİP FİYATI` olarak düşürülür.
    - Rozet `🏆 REKOR DİP` ➔ `🏷️ MAĞAZA DİBİ: Vatan Bilgisayar'daki en düşük fiyat! (Piyasada daha uygun: Hepsiburada 21.500 TL)` olarak güncellenir.
  - Mantıksal çelişki %100 oranında imha edilmiştir.

---

### 3.2. Alt Senaryo 3B: Tüm Pazarın Üzerinde Gerçek ATL (True Market ATL)

* **Ürün:** Zotac Gaming GeForce RTX 4070 Twin Edge 12GB GDDR6X
* **Fiyat:** 22.000 TL
* **Piyasa Durumu:** Hepsiburada: 24.500 TL, İtopya: 23.500 TL (Tüm rakipler daha pahalı).

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (GERÇEK ATL)]
```html
🔥 <b>TÜM ZAMANLARIN EN DİP FİYATI (ATL)</b>

📦 <b>(%12.0)</b> <a href="https://www.vatanbilgisayar.com/zotac-rtx-4070-twin-edge.html"><b>Zotac Gaming GeForce RTX 4070 Twin Edge 12GB GDDR6X</b></a>
🏪 <b>Vatan Bilgisayar</b> | Ekran Kartı

❌ <b>Eski:</b> <s>25.000 TL</s>
🔥 <b>Yeni:</b> <b>22.000 TL</b> (-3.000 TL, %12.0)

🏆 <b>REKOR DİP:</b> Tüm zamanların en ucuzu!

💡 <b>Piyasa:</b> Hepsiburada: 24.500 TL | İtopya: 23.500 TL
```
* **Teknik İyileştirmeler:**
  - Piyasada daha ucuz hiçbir alternatif bulunmadığı doğrulanarak `TÜM ZAMANLARIN EN DİP FİYATI (ATL)` unvanı hak edilerek verilmiştir.

---

### 3.3. Alt Senaryo 3C: Çapraz Mağaza Model Eki Koruması (Ti, Super, XT, GRE)

* **Hedef:** Gainward RTX 4070 Ti Super 16GB (34.000 TL)
* **Eski Arama:** Token boyu kısıtlaması nedeniyle `Ti` ve `Super` atılıyor; ürün düz `RTX 4070` (23.000 TL) ile eşleşiyordu.

```
+---------------------------+-----------------------------------+-----------------------------------+
| Aranan Ürün Modeli        | Eski Tokenizer Eşleşmesi (Hatalı) | Yeni Suffix Korumalı Eşleşme (Doğru)|
+---------------------------+-----------------------------------+-----------------------------------+
| RTX 4070 Ti Super 16GB    | Palit RTX 4070 Dual 12GB (23k TL) | Gigabyte RTX 4070 Ti Super (34k)  |
| RTX 4070 SUPER 12GB       | Asus Dual RTX 4070 12GB (23k TL)  | Galax RTX 4070 SUPER 12GB (26.5k) |
| Radeon RX 7900 GRE 16GB   | XFX Radeon RX 7900 XT (30k TL)    | Sapphire RX 7900 GRE (23k TL)     |
+---------------------------+-----------------------------------+-----------------------------------+
```

---

## 4. SENARYO 4: FİYAT HATASI / GLITCH ALARMLARI VE AKSESUAR İZOLASYONU (R1.4)

### 4.1. Alt Senaryo 4A: Ucuz Kablo ve Aksesuarların Glitch Alarmı Tetiklemesinin Önlenmesi

* **Ürün:** Type-C to USB Şarj ve Data Kablosu 1M
* **Fiyat Hareketi:** 80 TL ➔ 48 TL (-32 TL, %40.0 İndirim)

#### [ÖNCEKİ ZAYIF / HATALI FORMAT (32 TL İÇİN GLITCH ALARMI)]
```html
🚨 [FİYAT HATASI / GLITCH]
⚡ YÜKSEK İNDİRİM ORANI TESPİT EDİLDİ

📦 (%40.0) Type-C to USB Şarj ve Data Kablosu 1M
🏪 Vatan Bilgisayar

❌ Eski: 80 TL
🔥 Yeni: 48 TL (-32 TL, %40.0)
```
* **Kullanıcı Deneyimi Zayıflıkları:**
  - İndirim oranı %40 olduğu için bot otomatik olarak Tier 3 Glitch tetiği çekmiş ve tüm kanala acil durum alarmı basmıştır.
  - 32 TL tasarruf için gecenin bir yarısı fiyat hatası bildirimi almak kullanıcıların botu susturmasına (mute) veya silmesine neden oluyordu.

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (GLITCH ENGELLENDİ / SESSİZ İŞLEME)]
* **Yeni Karar:** `main.py` ve `notifier.py` üzerinde senkronize edilen Tier 3 kuralı:
  $$\text{Tier 3 Glitch} = (\text{İndirim} \ge \%35 \land \text{Tasarruf} \ge 1.000\text{ TL}) \lor (\text{Tasarruf} \ge 25.000\text{ TL} \land \text{İndirim} \ge \%30)$$
* **Sonuç:** 32 TL tasarruf 1.000 TL eşiğini geçemediği için Glitch bildirimi **KESİNLİKLE GÖNDERİLMEZ**, `is_qualified_discount` False döner.

---

### 4.2. Alt Senaryo 4B: Yüksek Tutarlı Gerçek Fiyat Hatası (Tier 3)

* **Ürün:** Corsair RM850x 850W 80+ Gold Tam Modüler Güç Kaynağı
* **Fiyat Hareketi:** 6.000 TL ➔ 3.600 TL (-2.400 TL, %40.0 İndirim)

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (GERÇEK GLITCH)]
```html
🚨 <b>[OLASI FİYAT HATASI / ACİL KUPON İHTİMALİ]</b>
⚡ <b>YÜKSEK İNDİRİM ORANI TESPİT EDİLDİ</b>

📦 <b>(%40.0)</b> <a href="https://www.vatanbilgisayar.com/corsair-rm850x-850w.html"><b>Corsair RM850x 850W 80+ Gold Tam Modüler Güç Kaynağı</b></a>
🏪 <b>Vatan Bilgisayar</b> | Güç Kaynağı

❌ <b>Eski:</b> <s>6.000 TL</s>
🔥 <b>Yeni:</b> <b>3.600 TL</b> (-2.400 TL, %40.0)
```
* **Teknik İyileştirmeler:**
  - Tasarruf tutarı 2.400 TL $\ge$ 1.000 TL ve indirim oranı %40.0 $\ge$ %35 olduğu için gerçek fiyat hatası olarak tescillenmiş ve anında bildirilmiştir.

---

### 4.3. Alt Senaryo 4C: Ekran Kartı Kategorisinde Destek Braketi ve Filament Bulaşması

* **Durum:** Ekran kartı kategorisinde listelenen "Cooler Master ARGB Universal GPU Destek Braket RTX 4090" (1.100 TL).
* **Eski Sonuç:** Peer benchmark sorgusu "RTX 4090" kelimesini görünce 1.100 TL'lik metal braketi taban fiyat kabul ediyor; 80.000 TL'lik gerçek Asus RTX 4090 sisteme girdiğinde "fiyatı piyasadan çok pahalı" sanılıyor veya tersine braket ucuz GPU sanılarak glitch alarmları tetikleniyordu.
* **Yeni Sonuç:** `database.py` `find_peer_benchmark(category="Ekran Kartı")` ve `is_accessory_for_category` fonksiyonları devreye girdi. `bracket`, `tutucu`, `riser`, `kablo`, `filament` anahtar kelimeleri tespit edilerek sorgu anında `None` döndürüldü ve ana donanım havuzu arındırıldı.

---

## 5. SENARYO 5: HAZIR SİSTEM PARÇA DEĞİŞİMİ (HARDWARE DRIFT) VE FİYAT GEÇMİŞİ SIFIRLAMA (R1.5)

### 5.1. Senaryo Bağlamı

* **Hazır Sistem:** ARES Oyuncu Bilgisayarı (`Gaming.gen.tr`)
* **Önceki Konfigürasyon:** RTX 5070 / Ryzen 7 7800X3D / 1TB SSD — Satış Fiyatı: 65.000 TL
* **Mağazanın Sessiz Değişikliği:** Satıcı aynı URL altında parçaları düşürdü: RTX 5060 / Ryzen 5 7500F / 512GB SSD — Satış Fiyatı: 45.000 TL
* **Yeni Başlık:** `ARES-5060 AMD Ryzen 5 7500F RTX 5060 Hazır Sistem`

#### [ÖNCEKİ ZAYIF / HATALI FORMAT (SAHTE 20.000 TL İNDİRİM ALARMI)]
```html
🚨 [FİYAT HATASI / GLITCH]
⚡ YÜKSEK İNDİRİM ORANI TESPİT EDİLDİ

📦 (%30.8) ARES-5070 AMD Ryzen 7 7800X3D RTX 5070 Hazır Sistem
🏪 Gaming.gen.tr | Hazır Sistem

❌ Eski: 65.000 TL
🔥 Yeni: 45.000 TL (-20.000 TL, %30.8)

🏆 REKOR DİP: Tüm zamanların en ucuzu!
```
* **Kritik Facia / Hata Boyutu:**
  1. Bot donanım değişimini fark edememiş veya başlığı güncelleyememiştir.
  2. Başlıkta halen "RTX 5070" yazarken fiyatın 65.000 TL'den 45.000 TL'ye düştüğünü iddia ederek yüzlerce kullanıcıyı "RTX 5070 sistem 45k'ya düştü!" diye yanıltmıştır.
  3. Kullanıcılar linke tıklayıp kasayı aldığında içinden RTX 5060 çıkmakta, tüketici hakem heyetine kadar gidebilecek mağduriyetler doğmaktadır.
  4. Eski 65k fiyat geçmişi veritabanında kaldığı için sistemin medyanı kalıcı olarak bozulmaktadır.

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (DONANIM SAPMASI BİLDİRİMİ)]
```html
🔄 <b>[HAZIR SİSTEM PARÇA DEĞİŞİMİ TESPİT EDİLDİ]</b>

📦 <a href="https://www.gaming.gen.tr/ares-gaming-pc"><b>ARES-5060 AMD Ryzen 5 7500F RTX 5060 Hazır Sistem</b></a>
🏪 <b>Gaming.gen.tr</b> | <b>Hazır Sistem</b>

⚠️ <b>Sistem içerisindeki ana donanım güncellendi:</b>
• GPU: RTX 5070 ➔ RTX 5060
• CPU: Ryzen 7 7800X3D ➔ Ryzen 5 7500F
• SSD: 1TB NVMe SSD ➔ 512GB NVMe SSD

❌ <b>Eski Konfigürasyon Fiyatı:</b> <s>65.000 TL</s>
📉 <b>Yeni Konfigürasyon Fiyatı:</b> <b>45.000 TL</b> (-20.000 TL, -%30.8)
📌 <i>Eski konfigürasyon fiyat geçmişi sıfırlandı; bu yeni donanım için takip başlatıldı.</i>
```
* **İnline Buton Düzeni:**
  ```
  [ 🔕 Bu Ürünü Sustur ] [ 📊 Fiyat Grafiği ]
  [ 🔍 Akakçe ]          [ ⚖️ Cimri ]
  [ 🎮 RTX 5060 Fiyatı (Akakçe)            ]
  [ 🧠 Ryzen 5 7500F Fiyatı (Akakçe)       ]
  [             🛒 Ürüne Git              ]
  ```
* **Teknik İyileştirmeler:**
  - `main.py` satır 1388'de `detect_hardware_drift` tetiklendi; `is_drift == True` olduğu anda indirim sayacı artırılmadı (`stats["price_drops"] == 0`).
  - `database.py` `update_hardware_spec` çağrılarak:
    1. Ürünün eski 65k, 63k, 62k fiyat kayıtları `price_history` tablosundan tamamen silindi (`DELETE FROM price_history WHERE product_id = ?`).
    2. Yeni başlık `ARES-5060 AMD Ryzen 5 7500F RTX 5060 Hazır Sistem` olarak güncellendi.
    3. `lowest_price` ve `current_price` 45.000 TL'ye eşitlendi.
    4. `DONANIM_GUNCELLEMESI_TABAN` adıyla temiz tek bir taban fiyat kaydı atıldı.
  - Bildirimde hangi parçaların değiştiği ok işaretleriyle (`RTX 5070 ➔ RTX 5060`) şeffaf biçimde sunuldu.

---

## 6. SENARYO 6: HEDEF FİYAT / SNIPING ALARMLARI VE PAZARLAMA BAŞLIĞI DOĞRULAMASI (R1.6)

### 6.1. Senaryo Bağlamı

* **Pazarlama Başlığı:** `SUPER DRAGON-4080 AMD Ryzen 5 7500F OEM Gaming PC`
* **Mağaza:** İtopya | **Fiyat:** 24.999 TL
* **Arka Plandaki Gerçek Donanım (JSON Spec):** `GPU: RTX 4060, CPU: Ryzen 5 7500F, RAM: 16GB, SSD: 512GB`
* **Kullanıcının Sniper Alarmı:** `Kelime: "4060", Tavan: 26.000 TL`

#### [ÖNCEKİ ZAYIF / HATALI FORMAT (SESSİZ ÇELİŞKİ)]
```html
🎯🎯🎯 HEDEF FİYAT ALARMI YAKALANDI! 🎯🎯🎯
4060 AVCISI: BELİRLENEN TAVANIN ALTINDA!

SUPER DRAGON-4080 AMD Ryzen 5 7500F OEM Gaming PC
İtopya | Hazır Sistem

Hedef Tavanınız: 26.000 TL
GÜNCEL FİYAT: 24.999 TL
Fırsat Marjı: Hedefinizden 1.001 TL daha ucuz!
https://www.itopya.com/super-dragon-gaming-pc
```
* **Kullanıcı Deneyimi Zayıflıkları:**
  1. Başlıkta kocaman "4080" yazarken sistemin "4060 Avcısı" olarak yakalanması kullanıcıda derin bir şüphe ve kafa karışıklığı uyandırıyor.
  2. Gerçek GPU'nun ne olduğu bildirimde yazmıyor; kullanıcı başlığa aldanıp sistemi RTX 4080 sanarak sipariş verebilir.

#### [İYİLEŞTİRİLMİŞ YENİ FORMAT (DONANIM UYUŞMAZLIK UYARILI)]
```html
🎯🎯🎯 <b>[HEDEF FİYAT ALARMI YAKALANDI!]</b> 🎯🎯🎯
⚡ <b>RTX 4060 HAZIR SISTEM AVCISI: BELİRLENEN TAVANIN ALTINDA!</b>

📦 <a href="https://www.itopya.com/super-dragon-gaming-pc"><b>SUPER DRAGON-4080 AMD Ryzen 5 7500F OEM Gaming PC</b></a>
🏪 <b>İtopya</b> | Hazır Sistem

⚠️ <b>DİKKAT:</b> Başlıktaki model adı ile gerçek GPU (RTX 4060) farklıdır!

⚙️ <b>Sistem Bileşenleri:</b> GPU: RTX 4060 | CPU: Ryzen 5 7500F | RAM: 16GB DDR5 | SSD: 512GB NVMe SSD
🎯 <b>Hedef Tavanınız:</b> 26.000 TL
💥 <b>GÜNCEL FİYAT:</b> <b>24.999 TL</b>
💰 <b>Fırsat Marjı:</b> Hedefinizden 1.001 TL daha ucuz!
```
* **İnline Buton Düzeni:**
  ```
  [ 🔕 Bu Ürünü Sustur ] [ 📊 Fiyat Grafiği ]
  [ 🔍 Akakçe ]          [ ⚖️ Cimri ]
  [ 🎮 RTX 4060 Fiyatı (Akakçe)            ]
  [ 🧠 Ryzen 5 7500F Fiyatı (Akakçe)       ]
  [             🛒 Ürüne Git              ]
  ```
* **Teknik İyileştirmeler:**
  - `notifier.py` `send_target_hit` içerisinde pazarlama başlığındaki model numaraları (`4090, 4080, 4070, 4060`) ile `spec["gpu"]` çapraz kontrole tabi tutuldu.
  - Uyuşmazlık durumunda sarı ikaz satırı eklendi: `⚠️ DİKKAT: Başlıktaki model adı ile gerçek GPU (RTX 4060) farklıdır!`.
  - Parsed donanım bileşenleri (`GPU: RTX 4060 | CPU: Ryzen 5 7500F | ...`) açıkça döküldü.
  - İnline klavyeye hem GPU hem de CPU için münferit Akakçe fiyat arama butonları entegre edildi.

---

## 7. SENARYO 7: ETKİLEŞİMLİ BUTONLAR, SUSTURMA AKIŞI VE BOT UX (R1.7)

### 7.1. Etkileşimli Buton Hiyerarşisi (Deal Keyboard Layout)

Kullanıcının mobil cihazda tek başparmakla rahatça erişebilmesi için buton mimarisi baştan sona yeniden tasarlandı:

```
+-----------------------------------------------------------------------+
| Satır 1: [ 🔕 Bu Ürünü Sustur ]      [ 📊 Fiyat Grafiği ]             | -> Hızlı Kontrol
| Satır 2: [ 🔍 Akakçe ]               [ ⚖️ Cimri ]                     | -> Genel Piyasa
| Satır 3: [ 🎮 RTX 5080 Fiyatı (Akakçe) ] [ 🧠 Ryzen 9 9900X3D (Akakçe)] | -> Münferit Parça
| Satır 4: [                        🛒 Ürüne Git                       ] | -> Doğrudan Satın Alma
+-----------------------------------------------------------------------+
```

### 7.2. Susturma (Mute / Unmute) ve Callback Akışı İyileştirmesi

#### [ÖNCEKİ ZAYIF / SPAM AKIŞI]
1. Kullanıcı `🔕 Bu Ürünü Sustur` butonuna basıyordu.
2. Bot Telegram'a `answerCallbackQuery` cevabı dönmüyordu (buton üzerinde sonsuz yükleniyor çarkı dönüyordu).
3. Bot sohbete YENİ BİR METİN MESAJI atıyordu: `"Ürün başarıyla susturuldu!"`.
4. Kanaldaki yüzlerce abonenin ekranına gereksiz bir bildirim düşüyor, sohbet kirleniyordu.
5. Kullanıcı fikrini değiştirirse ürünü tekrar sesliye alma imkanı yoktu.

#### [İYİLEŞTİRİLMİŞ YENİ DİNAMİK POPUP AKIŞI]
1. Kullanıcı `🔕 Bu Ürünü Sustur` butonuna basar.
2. Bot Telegram'a anında `answer_callback_query(show_alert=True, text="Ürün sessize alındı 🔕")` cevabı döner.
3. Kullanıcının ekranının ortasında zarif bir native mobil popup belirir; sohbete **SIFIR METİN MESAJI** atılır.
4. Mesajın altındaki buton dinamik olarak `edit_message_reply_markup` ile `🔔 Sesi Aç` haline dönüşür.
5. Kullanıcı `🔔 Sesi Aç` butonuna bastığında ürün veritabanında tekrar takibe alınır (`is_muted = 0`), popup ile bilgilendirilir ve buton tekrar `🔕 Bu Ürünü Sustur` haline geri döner.

### 7.3. Fiyat Grafiği Butonuna Mağaza Satın Alma Linki Entegrasyonu

* **Önceki Durum:** Kullanıcı `📊 Fiyat Grafiği` istediğinde yalnızca grafik resmi geliyordu; grafiği inceleyip ürünü almaya karar veren kullanıcı önceki mesaja geri dönüp link aramak zorunda kalıyordu.
* **Yeni Durum:** Gönderilen PNG grafik resminin altına `[ 🛒 Hepsiburada'da Gör ]` inline butonu eklendi; kullanıcı grafiği incelerken tek tıkla doğrudan mağazaya geçebilmektedir.

### 7.4. HTML Kaçırma (Escaping) ve Entity Güvenliği

* Tüm komutlarda (`/liste`, `/ara`, `/firsatlar`) URL adresleri `html.escape(url, quote=True)` fonksiyonuyla kapsüllenerek `href="..."` özniteliklerine yerleştirilmiştir.
* Tırnak (`"`), ampersand (`&`) veya kötü niyetli `<script>` etiketleri içeren dinamik URL'lerin Telegram API üzerinde `400 Bad Request: can't parse entities` hatası vermesi ve bildirim hattını tıkaması %100 engellenmiştir.

---

## 8. KARŞILAŞTIRMA ÖZET TABLOSU (SUMMARY MATRIX)

| # | İnceleme / Bildirim Alanı | Eski Zayıf Davranış | Yeni Broadcast-Grade Standart | Sağlanan Fayda |
|---|---------------------------|---------------------|-------------------------------|----------------|
| **1** | **Standart İndirimler** | İndirim yüzdesi gizli, ham float'lar, mağaza ile aynı satıcı rozeti | Front-loaded yüzde (`%25.0`), profesyonel binlik ayracı, temiz mağaza satırı | Anında kavrayış, sıfır görsel kirlilik |
| **2** | **Kupon & Taksit** | Net fiyat belirsiz, perakende ürünlerde yanıltıcı "taksit yok" metni | Net fiyat vurgusu (`🔥 Net Fiyat`), kupon detayı, otomatik 3-6 taksit rehberliği | Satın alma kararını hızlandırma, tam şeffaflık |
| **3** | **Sahte İndirimler** | <3 geçmişte sahte alarmı, 0 farkta `(+0 TL)`, başlıkta `SICAK FIRSAT` | <3 veride temiz karşılama, sıfır-fark temizliği, `ŞÜPHELİ İNDİRİM` başlık koruması | Manipülatif indirimleri ifşa etme, sıfır kafa karışıklığı |
| **4** | **ATL vs Mağaza Dibi** | Rakipte daha ucuzken `TÜM ZAMANLARIN EN DİP FİYATI` hezeyanı | Rakip ucuz/eşitse otomatik `MAĞAZA DİBİ` rozetine düşürme (downgrade) | Botun güvenilirliğini %100 koruma |
| **5** | **Çapraz Mağaza Eşleşmesi** | `Ti`, `Super`, `XT`, `GRE` atılıyor; RTX 4070 Ti Super düz 4070 ile eşleşiyor | Model eki koruması; yalnızca birebir varyantlar arası karşılaştırma | Doğru piyasa analitiği, sıfır hatalı eşleşme |
| **6** | **Fiyat Hataları (Glitch)** | 35 TL düşen 80 TL'lik kablo için sirenli acil durum glitch alarmı | `Tasarruf >= 1.000 TL` sert eşiği; aksesuar ve parantez filtreleri | Bildirim yorgunluğunu ve gereksiz alarmları önleme |
| **7** | **Donanım Sapması (Drift)** | Parçası düşen kasaya "20.000 TL indirim" alarmı ve eski fiyat geçmişi | Parça değişimi tespiti, eski geçmişin silinmesi, yeni taban kaydı | Tüketiciyi koruma, veritabanı hijyeni |
| **8** | **Hedef Sniping** | Başlıktaki sahte 4080 ibaresine aldanıp sessizce alarm verme | Başlık vs donanım çelişki uyarısı (`⚠️ DİKKAT`), gerçek spec dökümü | Sahte pazarlama hilelerine karşı tam kalkan |
| **9** | **Etkileşim & Susturma** | Susturunca sohbete yeni mesaj basma (spam), tek yönlü susturma | Native alert popup (`show_alert`), dinamik buton dönüşümü (`Sesi Aç`) | Sıfır sohbet spam'i, kusursuz mobil ergonomi |

---
*Rapor Sonu — Yapı Nişi v2 & Fiyat Alarm Botu Mühendislik Ekibi*
