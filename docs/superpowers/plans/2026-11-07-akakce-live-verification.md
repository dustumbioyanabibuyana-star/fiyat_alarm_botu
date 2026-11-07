# Akakçe Canlı Doğrulama ve Sahte İndirim Kalkanı Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fiyat alarmı / indirim bildirimi tetiklendiğinde Akakçe piyasa verisini canlı ve önbellekli (TTL) olarak sorgulayan, mağazanın indiriminin gerçek mi yoksa piyasadan pahalı (sahte) mi olduğunu doğrulayan ve Telegram bildiriminde piyasa rekorunu/uyarısını gösteren hibrit doğrulama sistemini inşa etmek.

**Architecture:** 
1. `akakce_verifier.py`: `curl_cffi` ile çalışan, donanım model eşleme korumalı (7800X3D vs 9800X3D gibi yanlış eşleşmeleri engelleyen), Akakçe en ucuz fiyatını ve doğrudan ürün URL'sini çıkaran modül.
2. `database.py`: 2 saatlik TTL önbelleği sağlayan `market_benchmarks` SQLite tablosu ve CRUD metotları.
3. `analytics.py` & `notifier.py`: Akakçe piyasa taban fiyatı ile mağaza fiyatını kıyaslayarak sahte indirim damgası (`⚠️ AKAKÇE UYARISI: Piyasada daha ucuz!`) veya piyasa rekoru (`🏆 TÜM PİYASANIN EN UCUZU`) ekleyen ve Akakçe butonunu doğrudan ürün sayfasına bağlayan entegrasyon.
4. `main.py`: Yalnızca alarm adayı ürünler için güvenli ve zaman aşımlı doğrulama çağıran koruma katmanı.

**Tech Stack:** Python 3.14, `curl_cffi`, `beautifulsoup4`, SQLite3, `pytest`, Telegram Bot API.

**Spec:** Akakçe Hibrit Canlı Doğrulama & Sahte İndirim Kalkanı Tasarımı.

---

## Global Constraints

- **Sıfır Bot Engeli / Sıfır Gecikme:** Akakçe tüm kataloğa değil, yalnızca Telegram'a gönderilecek indirim adaylarına (günde 10-25 kez) sorgulanır.
- **2 Saatlik Akıllı TTL Önbelleği:** Aynı model için 2 saat içinde yapılan tekrarlı sorgular SQLite'tan 0 ms gecikmeyle döner.
- **Donanım Model Token Koruması:** `9800X3D` aramasında Akakçe'nin ilk sırada getirdiği `7800X3D` gibi popüler/sponsorlu yabancı modeller kesinlikle filtrelenir; sadece hedef modeli içeren sonuçlar kabul edilir.
- **Test İzolasyonu:** Pytest testleri asla harici ağa çıkmaz; tüm HTTP yanıtları mock'lanır.
- **Hata Toleransı (Fail-Safe):** Akakçe zaman aşımına uğrarsa veya engellenirse bot asla çökmez, mevcut mağaza içi indirim analitiğiyle bildirimi gecikmesiz iletir.

---

## Review Focus

1. **Arama Sonucu Model Karışması:** Akakçe arama sonuçlarında 7800X3D veya RTX 5070'in 9800X3D veya RTX 5080 yerine seçilmesi engellenmelidir.
2. **Ağ Zaman Aşımı / HTTP Hatası:** Akakçe 503 veya timeout döndürdüğünde bildirim akışı tıkanmamalı, hata loglanıp mevcut bildirim gönderilmelidir.
3. **Fiyat Formatı Ayrıştırma:** Akakçe'deki `22.795,78 TL+123 FİYAT` veya `22.999TL` gibi değişken metin formatları kusursuz `float` değerine çevrilmelidir.
4. **Önbellek Eskimesi (TTL Expiry):** 2 saatten eski önbellek kayıtları yenilenmeli, 2 saatten yeniler doğrudan döndürülmelidir.
5. **Doğrudan Akakçe Linki Entegrasyonu:** Doğrulanan ürün için Akakçe butonu genel arama URL'si yerine doğrudan `...fiyati,12345.html` linkini kullanmalıdır.

---

### Task 1: Veritabanı Önbellek Katmanı (`market_benchmarks`)

**Files:**
- Modify: `database.py`
- Test: `tests/test_akakce_verifier.py`

- [x] **Step 1:** `tests/test_akakce_verifier.py` dosyasını oluştur ve `get_market_benchmark` / `save_market_benchmark` için başarısız olan (failing) testleri yaz.
- [x] **Step 2:** `tests/test_akakce_verifier.py` testini çalıştır ve başarısız olduğunu doğrula (`pytest tests/test_akakce_verifier.py`).
- [x] **Step 3:** `database.py` içine `market_benchmarks` tablosunu ve `get_market_benchmark(search_key, max_age_hours=2)` ile `save_market_benchmark(...)` metotlarını ekle.
- [x] **Step 4:** Testleri tekrar çalıştır ve veritabanı önbellekleme testlerinin geçtiğini doğrula.
- [x] **Step 5:** Commit yap: `git commit -m "feat(db): add market_benchmarks table and cache methods for price comparison"`.

---

### Task 2: Akakçe Doğrulama Modülü (`akakce_verifier.py`)

**Files:**
- Create: `akakce_verifier.py`
- Test: `tests/test_akakce_verifier.py`

- [x] **Step 1:** `tests/test_akakce_verifier.py` içine Akakçe arama HTML ayrıştırma, token eşleme (9800X3D vs 7800X3D filtresi), en ucuz fiyat çıkarma ve timeout toleransı testlerini yaz.
- [x] **Step 2:** Testleri çalıştır ve eksik modül nedeniyle başarısız olduğunu doğrula.
- [x] **Step 3:** `akakce_verifier.py` dosyasını oluştur:
  - `clean_search_query` ve `hardware_parser` kullanarak anahtar model kelimelerini belirle.
  - `curl_cffi` ile `https://www.akakce.com/arama/?q=...` sorgula (`impersonate="chrome124"`).
  - HTML'den ürün adaylarını ayrıştır, model token korumasını uygula.
  - En ucuz fiyatı, satıcı sayısını ve doğrudan ürün URL'sini döndür.
  - `Database` önbelleğini kontrol et ve güncelle.
- [x] **Step 4:** Testleri çalıştır ve tüm birim testlerin geçtiğini doğrula (`pytest tests/test_akakce_verifier.py`).
- [x] **Step 5:** Commit yap: `git commit -m "feat: implement akakce_verifier with model guard and curl_cffi"`.

---

### Task 3: Analitik ve Bildirim Katmanı Entegrasyonu (`analytics.py` & `notifier.py`)

**Files:**
- Modify: `analytics.py`
- Modify: `notifier.py`
- Test: `tests/test_akakce_verifier.py`

- [x] **Step 1:** `tests/test_akakce_verifier.py` içine Akakçe doğrulama verisine göre:
  - Mağaza fiyatı Akakçe'den yüksekse sahte indirim uyarısı üretme,
  - Mağaza fiyatı Akakçe'den düşük veya eşitse piyasa rekoru rozeti üretme,
  - Akakçe butonunu doğrudan ürün URL'si ile güncelleme testlerini yaz.
- [x] **Step 2:** Testleri çalıştır ve başarısız olduğunu doğrula.
- [x] **Step 3:** `analytics.py` içindeki `analyze_discount` fonksiyonuna `akakce_benchmark: Optional[Dict[str, Any]] = None` parametresini ekle; piyasa karşılaştırma mantığını entegre et.
- [x] **Step 4:** `notifier.py` içindeki `format_price_drop_message` ve `_build_action_buttons` fonksiyonlarını Akakçe rozeti ve doğrudan URL destekleyecek şekilde güncelle.
- [x] **Step 5:** Testleri çalıştır ve geçtiğini doğrula (`pytest tests/test_akakce_verifier.py`).
- [x] **Step 6:** Commit yap: `git commit -m "feat(notifier): integrate akakce benchmark badge and direct link buttons"`.

---

### Task 4: Motor Entegrasyonu ve Fail-Safe Koruması (`main.py`)

**Files:**
- Modify: `main.py`
- Test: `tests/test_akakce_verifier.py`

- [x] **Step 1:** `tests/test_akakce_verifier.py` içine `main.py` motorunun fiyat düşüşü anında `verify_product_price` çağrısını ve hata anında kesintisiz devam edişini doğrulayan entegrasyon testini yaz.
- [x] **Step 2:** `main.py` içinde fiyat düşüşü tespit edildiğinde (yalnızca bildirim gönderilecek ürünler için) `akakce_verifier` sorgusunu çalıştıracak kodu ekle.
- [x] **Step 3:** Tüm test paketini çalıştır (`pytest`) ve 757+ testin tamamının yeşil olduğunu doğrula.
- [x] **Step 4:** Commit yap: `git commit -m "feat(engine): wire akakce verification into main price drop pipeline"`.

---

### Task 5: Canlı Doğrulama, Git Push ve Bot Yeniden Başlatma

**Files:**
- Verify: Canlı bot ve senkronizasyon

- [x] **Step 1:** Canlı `test_alarm.py` veya CLI test betiği ile gerçekçi bir 9800X3D senaryosunu test et.
- [x] **Step 2:** Değişiklikleri `c:\Users\Abrex\Documents\Yapı Nişi v2\fiyat_alarm_botu` kopyasına senkronize et.
- [x] **Step 3:** GitHub'a pushla (`git push origin master`).
- [x] **Step 4:** Canlı bot sürecini güvenli şekilde yeniden başlat ve logları doğrula.
