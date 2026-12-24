# Görev kontrollerinin kalitesi

Her görevin doğru çözümü bilerek küçük küçük bozuldu ve kontrolün bunu fark edip etmediğine bakıldı (bkz. `benchmark/check_quality.py`). Model çağrılmadı.

**40 hatanın 37 tanesi yakalandı (%92).** Kaçanlar ya kontrolde bir boşluktur ya da davranışı değiştirmeyen bir farktır; hangisi olduğuna bir insan bakmalı.

| Görev | Yakalanan | Kaçan |
| --- | ---: | ---: |
| humanize-oxford-comma | 4/4 | 0 |
| boltons-a10n-short | 2/2 | 0 |
| boltons-flatten-depth | 9/9 | 0 |
| clsx-map | 8/8 | 0 |
| ms-fortnight | 8/11 | 3 |
| cachetools-fullness | 2/2 | 0 |
| mux-method-spaces | 1/1 | 0 |
| slugify-negative-length | 3/3 | 0 |

## Kaçanlar

- **ms-fortnight**, src/index.ts:11: `` type Fortnights = 'fortnights' | 'fortnight'; `` → satır silindi
- **ms-fortnight**, src/index.ts:21: `` | Fortnights `` → satır silindi
- **ms-fortnight**, src/index.ts:80: `` /^(?<value>-?\d*\.?\d+) *(?<unit>milliseconds?|msecs?|ms|seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|w|fortnights?|months?|mo|years?|yrs?|y)?$/i.exec( `` → `` /^(?<value>-?\d*\.?\d+) *(?<unit>=milliseconds?|msecs?|ms|seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|w|fortnights?|months?|mo|years?|yrs?|y)?$/i.exec( ``
