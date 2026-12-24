# Bağımsız doğrulama

[English](en/verification.md)

README'deki ve [measurements.md](measurements.md)'deki sayıları şimdiye kadar yalnızca bu projeyi geliştirenler ölçtü. Bu belge, aynı sayıları **başkalarının** nasıl kontrol edeceğini anlatır. Üç ayrı soru var; her birinin cevabını farklı kişiler verir.

| Soru | Kim cevaplar | Araç | Süre |
| --- | --- | --- | --- |
| 1. Aynı kodda aynı sayılar çıkıyor mu? | Herkes, GitHub'ın makineleri | `benchmark/reproduce/run.py`, *reproduce measurements* iş akışı | ~5 dk, makine |
| 2. Bulgular gerçekten doğru mu? AUC'nin dayandığı "sorunlu commit" etiketi doğru mu? | En az 2 insan, birbirinden habersiz | `benchmark/labeling/` | Kişi başı 2–3 saat |
| 3. Agent, geliştirenlerin görmediği görevlerde ne kadar başarılı? | Görevi kendisi yazan bir dış kullanıcı | `tokenwise benchmark` | Kişi başı yarım gün |

## 1. Tekrar üretme

```bash
pip install -e ".[impact]" ruff==0.16.9 bandit==1.9.4
python benchmark/reproduce/run.py --check
```

- 12 açık kaynak depo, [repos.toml](../benchmark/reproduce/repos.toml)'daki sabit commit'lerden klonlanır.
- Her birinde kullanıcının çalıştıracağı komutlar çalışır: `tokenwise scan --tools ruff,bandit` ve `tokenwise calibrate`.
- `--check`, sonucu [expected.json](../benchmark/reproduce/expected.json) ile karşılaştırır. Bulgu sayısı %5'ten, herhangi bir AUC 0,02'den fazla oynarsa iş başarısız olur.
- Model çağrılmaz, API anahtarı gerekmez.

Aynı işi GitHub da çalıştırır: depoda **Actions → reproduce measurements → Run workflow**. İş her ayın 1'inde kendiliğinden ve bu klasörlere dokunan her PR'da da çalışır. Ham çıktılar ve gözden geçirme tabloları iş sayfasından indirilir. Fork eden herkes aynı işi kendi hesabında çalıştırabilir.

Bu adım ölçümün **tekrarlanabilir** olduğunu gösterir. Doğru olduğunu göstermez: kodu da ölçütü de biz yazdık. Doğruluğu 2. ve 3. adımlar sınar.

## 2. İnsanların etiketlemesi

Şu an yayımlanan yanlış alarm oranı (~%10), 47 bulguya yapay zekânın (Claude) koyduğu etiketlerden çıktı. AUC ise "sonraki 20 commit içinde aynı koda dokunan bir düzeltme geldi" varsayımına dayanıyor. İkisini de insanlar kontrol etmeli.

**Hazırlık:** Tablolar hazır, [`benchmark/labeling/sheets/`](../benchmark/labeling/sheets) klasöründe. Yeniden üretmek için:

```bash
python benchmark/reproduce/run.py
python benchmark/labeling/make_sheets.py .reproduce/results benchmark/labeling/sheets
```

İki dosya var; ikisi de Excel'de ya da Google Sheets'te açılır:

- **`findings.csv`:** Her kuraldan en fazla 12 bulgu, toplam 78. Her satırda bulgunun iddiası ve GitHub'da tam o satıra giden bir bağlantı var.
- **`regressions.csv`:** "Sorunlu" etiketi almış 30 commit. Her satırda o commit'e ve onu sorunlu yapan düzeltmeye giden bağlantılar var.

Örnekler sabit bir tohumla seçilir; herkes aynı satırları alır. `.key.json` dosyaları puanlama için satırların kuralını tutar. Gözden geçirenlere yalnızca `.csv` dosyalarını gönder.

**Gözden geçirenler:** Python ya da JavaScript okuyabilen, projeyle ilgisi olmayan en az iki kişi. Örneğin bölümden iki arkadaş ya da staj yerinden iki geliştirici. Birbirlerinin cevaplarını görmemeliler. Her satırın `karar` sütununa şunlardan birini yazarlar:

- `d`: doğru. Bulgu gerçek ya da düzeltme gerçekten bu commit'in bozduğu bir şeyi onarıyor.
- `y`: yanlış. Yanlış alarm ya da düzeltmenin bu commit'le ilgisi yok.
- `?`: emin değilim.

Gözden geçirenlere verilecek kısa yönerge:

> **Bulgular:** "Bu kod parçası iddia edilen sorunu gerçekten taşıyor mu?" sorusunu cevapla. Sorunun düzeltilmeye değer olup olmadığı ayrı bir soru; burada sorulmuyor. Örneğin karmaşıklığı 21 denen bir fonksiyon gerçekten o kadar dallanıyorsa cevap `d`.
>
> **Commit'ler:** İki bağlantıyı da aç. "Düzeltme, bu commit'in getirdiği ya da bozduğu bir şeyi mi onarıyor?" Yalnızca aynı dosyaya dokunuyorsa, ama başka bir şeyi düzeltiyorsa cevap `y`.

**Sonuç:**

```bash
python benchmark/labeling/score.py benchmark/labeling/sheets ayse/findings.csv mehmet/findings.csv
python benchmark/labeling/score.py benchmark/labeling/sheets ayse/regressions.csv mehmet/regressions.csv
```

Her gözden geçiren için şunlar çıkar:
- yanlış alarm oranı ya da yanlış etiket oranı, %95 güven aralığıyla;
- bulgularda kural başına döküm;
- iki gözden geçirenin şans dışı uyumu (Cohen's kappa).

Kappa 0,4'ün altındaysa iki kişi "doğru"yu farklı anlıyor demektir. O durumda önce ayrıştıkları satırları birlikte konuşun, sonra sayıya güvenin.

Bu iki sayı (yanlış alarm oranı ve etiket doğruluğu), aralıklarıyla birlikte README'ye yazılır. Kişiler kabul ederse adlarıyla, etmezse "iki dış gözden geçiren" diye.

## 3. Görmediğimiz görevler

Agent'ın 15/18 sonucu, araç o görevlerde görülen hatalara göre düzeltildikten sonra alındı. Gerçek başarıyı ancak geliştirenlerin hiç görmediği görevler gösterir.

- **Görevler:** Dış bir kullanıcı kendi projesinden 10–20 görev yazar. Her görevin bir kontrol betiği olur: değişiklikten önce başarısız, doğru değişiklikten sonra başarılı. Biçim README'deki "Karşılaştırma testi" bölümünde.
- **Kilitleme:** Görevler çalıştırılmadan önce bir commit'e kilitlenir. Commit'in kimliği (SHA) README'ye yazılır. Böylece görevler sonuca bakıp değiştirilemez.
- **Çalıştırma:** O kişi kendi API anahtarıyla `tokenwise benchmark <görevler.toml>` komutunu bir kez çalıştırır ve `results.md` dosyasını olduğu gibi paylaşır.
- **Raporlama:** Başarısız görevler de raporda kalır. Bu görevlere göre araçta yapılan bir düzeltme, sonraki ölçümün "görülmemiş görev" sayılmasını bozar. O görevler bundan sonra "görülmüş" diye ayrı raporlanır.

## 4. Dosya seçimi, kontrol kalitesi ve büyük depo

23 Aralık 2026'da model çağırmadan ölçüldü. Görevler projenin kendi 20 görevi, yani sonuçlar görülmüş görevler içindir.

- **Kontroller:** Doğru çözümler 64 yerde bilerek bozuldu, kontroller 46'sını (%72) yakaladı. Örneğin Escape görevinin kontrolü yalnızca dosyada "Escape" yazıp yazmadığına bakıyordu. Dokuz betik davranışı sınayacak şekilde değiştirildi: 63 bozmanın 59'u (%94) yakalanıyor. Kalan 4 bozma incelendi, davranışı değiştirmiyor.
- **Dosya seçimi:** Modele sormadan, yalnızca istekte geçen adlarla gereken dosya 20 görevin 13'ünde bulunuyordu. Kaçan 7 görevde istek dosyanın adını açıkça yazıyordu ama araç buna bakmıyordu. Artık bakıyor: 20/20, toplam 2 fazladan dosya. Dosya ya da fonksiyon adı vermeyen isteklerde iş hâlâ modele kalır ve orada recall bilinmiyor.
- **Büyük depo:** Django (3.047 dosya, yaklaşık 4,76 milyon token). Harita ilk seferde 2,3 sn, sonra 0,04 sn. İki sınır görüldü: harita bütçeye sığmak için yalnızca dosya yollarına iniyor, yani seçici model fonksiyon adlarını görmüyor; 2.000 dosyanın üstünde yönlendirici import grafiğini kullanmıyor.

## 5. Gerçek modellerle ölçüm

23 Aralık 2026, GitHub Actions makineleri (yalnızca işlemci), `.github/workflows/local-models.yml`. Hücreler üç tekrardan kaçının çözüldüğünü gösterir (önce → sonra).

| Görev | 1.5b | 3b | 7b | Merdiven |
| --- | :---: | :---: | :---: | :---: |
| typo | 0 → 3 | 0 → 3 | 3 → 3 | 3 → 3 |
| discount | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| remove-missing | 0 → 0 | 3 → 3 | 0 → 3 | 3 → 3 |
| format-price | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| restock-validation | 0 → 0 | 3 → 3 | 0 → 3 | 3 → 3 |
| iot-plant-profile | 0 → 0 | 3 → 0 | 1 → 3 | 0 → 3 |
| mobil-health | 0 → 0 | 0 → 3 | 0 → 3 | 0 → 3 |
| tuglang-else | 0 → 0 | 0 → 2 | 0 → 3 | 0 → 3 |
| su-server-traversal | 0 → 0 | 0 → 0 | 0 → 3 | 0 → 0 |
| staj-greedy-seed | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| alien-bullet-hit | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| **Toplam (33)** | 0 → 3 | 9 → 14 | 4 → 21 | 9 → 18 |

Düzeltilen hatalar:
- Modeller talimattaki örnek yolu (`src/shop/cart.py`) cevaba kopyalıyordu; doğru olabilecek değişiklik "bulunamadı" diye reddediliyordu. Artık örnek yol yok, istem gerçek yolla bitiyor ve yolu yanlış olan değişiklik, satırları hangi dosyada varsa oraya uygulanıyor.
- Gereksiz `NEED_FILES`: modeller zaten gösterilen dosyayı istiyordu.
- Hiçbir şeyi değiştirmeyen cevap başarısız deneme sayılmıyordu; artık yeniden deneniyor.

Sınırlar:
- Düzeltmeler bu görevlerdeki hatalar görülerek yapıldı; yeni görevlerde sonuç daha düşük olabilir.
- 3b, `iot-plant-profile` görevinde geriledi (3 → 0).
- Merdiven 7b'yi tek başına geçemedi: küçük model uygulanabilen ama yanlış bir değişiklik verince iş büyüğe geçmiyor. `check` komutu yazılırsa geçer; bu ölçümde yazılı değildi.
- Kalan görevlerin (büyük projeler) ölçümü bu tablo yazılırken sürüyordu. Claude ve diğer büyük modeller ölçülmedi.

## 6. 1.1.0 ölçümü ve görülmemiş görevler

23 Aralık 2026, aynı makineler ve modeller. Görülmemiş görevler (`benchmark/unseen`) model çalıştırılmadan önce commit edildi; 1.0.0 ve 1.1.0 aynı görevlerde çalıştırıldı (1.0.0 → 1.1.0):

| Görülmemiş görev | 1.5b | 3b | 7b | Merdiven |
| --- | :---: | :---: | :---: | :---: |
| humanize-oxford-comma | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 3 |
| cachetools-fullness | 0 → 0 | 2 → 0 | 0 → 3 | 0 → 3 |
| clsx-map | 0 → 0 | 0 → 0 | 3 → 3 | 0 → 0 |
| mux-method-spaces | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 3 |
| boltons-a10n-short | 0 → 0 | 0 → 0 | 3 → 0 | 3 → 0 |
| boltons-flatten-depth | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| ms-fortnight | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| **Toplam (21)** | 0 → 0 | 2 → 0 | 6 → 6 | 3 → 9 |

- `slugify-negative-length` 1.1.0 ile ölçülemedi: 7b modeli 30 dakikada cevap vermedi. 1.0.0'da hiçbir model çözememişti (0/12).
- `boltons-a10n-short` geriledi: 7b doğru cevabı yazmış ama bloğu `>>>>>>> REPLACE` yerine `=======` ile kapatmış, tokenwise cevabı reddetmişti. Bu ölçümden sonra düzeltildi; modelin aynı cevabı artık kontrolü geçiyor. Tablo düzeltmeden önceki sonuçtur ve bu görev artık görülmüş sayılmalı.
- Kural ihlali sayılabilecek bir nokta: "istenen dosya bağlama sığmıyor" düzeltmesi yapılırken `mux` görevinin hatası da görülmüştü (aynı hata bilinen bir görevde de vardı). `mux` bundan sonra görülmüş sayılmalı; o çıkarılırsa merdiven 3 → 6 (18 denemede).
- Bilinen 11 görevde toplam: 1.5b 3 → 3, 3b 14 → 18, 7b 21 → 22, merdiven 18 → 18. Yani bilinen görevlerde kazanç küçük. `su-server` merdivende düzeldi, `typo` geriledi. Bu 11'in dışındaki `kargo` görevinde merdiven 3 → 0 geriledi.
- Yalnızca 1.1.0 ile ölçülen 12 bilinen görev daha var (gateway, kelime, nlp, istakip, netprobe, kargo). Onlarla birlikte 23 görevde: 1.5b 3/69, 3b 27/69, 7b 37/69, merdiven 36/69. `rag` görevleri bir zaman aşımı yüzünden yarım kaldı. Zaman aşımı artık yalnızca o denemeyi başarısız sayıyor.
- Aynı model aynı soruya çoğunlukla aynı cevabı verir; üç tekrar üç bağımsız deneme değildir. Asıl örnek sayısı görev sayısıdır ve azdır.

## 7. 1.2.0 ölçümü ve 12 yeni görülmemiş görev

24 Aralık 2026, aynı makineler ve modeller. Yeni görevler (`benchmark/unseen2`) model çalıştırılmadan önce commit edildi. İlk set (`benchmark/unseen`) 1.2.0 geliştirilirken artık biliniyordu, bu yüzden görülmemiş sayılmaz. Tablolar 1.1.0 → 1.2.0.

| Toplam | 1.5b | 3b | 7b | Merdiven |
| --- | :---: | :---: | :---: | :---: |
| 23 proje görevi (69) | 3 → 6 | 27 → 27 | 37 → 40 | 36 → 42 |
| İlk dış set, 7 görev (21) | 0 → 0 | 0 → 0 | 6 → 9 | 9 → 15 |
| **Yeni görülmemiş 12 görev (36)** | 0 → 0 | 6 → 6 | 6 → 9 | 9 → 9 |

Yeni görülmemiş görevler:

| Görev | 1.5b | 3b | 7b | Merdiven |
| --- | :---: | :---: | :---: | :---: |
| schedule-clear-count | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| dotenv-get-key-default | 0 → 0 | 0 → 0 | 3 → 3 | 0 → 3 |
| tenacity-stop-below-one | 0 → 0 | 0 → 0 | 3 → 3 | 3 → 3 |
| tomli-loads-bytes | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| semver-clean-non-string | 0 → 0 | 3 → 3 | 0 → 3 | 3 → 3 |
| minimist-numbers-off | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| mitt-once | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| dequal-invalid-dates | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| gohumanize-leading-space | 0 → 0 | 3 → 3 | 0 → 0 | 3 → 0 |
| uuid-contains | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| cast-yes-no | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |
| cli-remove-option | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 |

Bilinen görevlerde sonucu değişenler (diğerleri aynı kaldı):

| Görev | 1.5b | 3b | 7b | Merdiven |
| --- | :---: | :---: | :---: | :---: |
| boltons-a10n-short | 0 → 0 | 0 → 0 | 0 → 3 | 0 → 3 |
| clsx-map | 0 → 0 | 0 → 0 | 3 → 3 | 0 → 3 |
| format-price | 0 → 0 | 0 → 0 | 1 → 1 | 0 → 3 |
| istakip-password-length | 0 → 3 | 3 → 3 | 3 → 3 | 3 → 3 |
| kelime-wer | 0 → 0 | 0 → 0 | 0 → 3 | 0 → 3 |
| nlp-aux-vp | 0 → 0 | 3 → 3 | 0 → 0 | 3 → 0 |
| typo | 0 → 0 | 3 → 3 | 3 → 3 | 0 → 3 |

- **Görülmemiş görevlerde merdiven ilerlemedi (9 → 9).** Kazanç bilinen görevlerde. 12 yeni görevin 8'ini hiçbir model çözemedi.
- **Merdiven 7b'den belirgin biçimde iyi değil.** 3 milyar parametreden küçük modeller düzenlemediği için üç modelli bu merdiven artık orta zorluktaki işe 7b ile başlıyor.
- **İki gerileme bundan kaynaklanıyor:** `nlp-aux-vp` ve `gohumanize-leading-space` görevlerini 3b çözüyor, 7b çözemiyor. Merdiven ikisinde de 3 → 0 oldu.
- **Düzeltmesi yetmeyenler:** `staj-greedy-seed`, `kargo-delete-owner` ve `kelime-chunker-validate` için de düzeltme yapıldı, görevler hâlâ çözülmüyor.
- **`dequal-invalid-dates` artık görülmüş sayılmalı.** 7b kodu doğru değiştirmiş, test dosyasındaki satırı tutturamadığı için cevabı reddedilmişti. Bu ölçümden sonra düzeltildi; tablo düzeltmeden öncedir. Düzeltmeden sonra 18 görevle yapılan kontrol ölçümünde 7b ve merdiven bu görevi 3/3 çözdü. Diğer 17 görevde tek fark, 1.5b'nin `istakip-password-length` görevinde 3 → 0 olması.
- `rag` görevleri (1.1.0'da yarım kalmıştı) 1.2.0'da: 7b 6/6, merdiven 3/6. `slugify-negative-length` ilk kez ölçüldü: 0/12.
- Aynı model aynı soruya çoğunlukla aynı cevabı verir. Asıl örnek sayısı görev sayısıdır ve azdır.

## Durum

| Adım | Durum |
| --- | --- |
| 1. Tekrar üretme | Hazır. 19 Kasım 2026'da 12 depoda belgedeki sayılar çıktı: bulgu sayıları birebir aynı, AUC değerleri ±0,01 içinde, ortalama 0,706 |
| 2. İnsan etiketleri | Tablolar hazır, gözden geçiren bekleniyor |
| 3. Görülmemiş görevler | Gönüllü kullanıcı bekleniyor |
| 4. Kontrol kalitesi, büyük depo | Ölçüldü (yukarıda) |
| 5. Üç model, üç tekrar | 25 proje görevinde ve dışarıdan 20 görevde ölçüldü (bölüm 5–7) |
