# Görev kontrollerinin kalitesi

Her görevin doğru çözümü bilerek küçük küçük bozuldu ve kontrolün bunu fark edip etmediğine bakıldı (bkz. `benchmark/check_quality.py`). Model çağrılmadı.

**63 hatanın 59 tanesi yakalandı (%94).** Kaçanlar ya kontrolde bir boşluktur ya da davranışı değiştirmeyen bir farktır; hangisi olduğuna bir insan bakmalı.

| Görev | Yakalanan | Kaçan |
| --- | ---: | ---: |
| netprobe-chunk-size | 1/2 | 1 |
| netprobe-logger-with | 2/2 | 0 |
| nlp-aux-vp | 1/1 | 0 |
| nlp-predict-main | 5/5 | 0 |
| rag-settings-env | 3/3 | 0 |
| rag-widget-escape | 6/6 | 0 |
| istakip-password-length | 5/5 | 0 |
| istakip-atomic-config | 2/2 | 0 |
| gateway-breaker-validate | 5/5 | 0 |
| gateway-office-is-open | 2/2 | 0 |
| gateway-negative-words | 1/3 | 2 |
| kelime-chunker-validate | 1/1 | 0 |
| kelime-wer | 3/3 | 0 |
| iot-plant-profile | 4/4 | 0 |
| staj-greedy-seed | 2/3 | 1 |
| su-server-traversal | 6/6 | 0 |
| kargo-delete-owner | 2/2 | 0 |
| tuglang-else | 1/1 | 0 |
| mobil-health | 2/2 | 0 |
| alien-bullet-hit | 5/5 | 0 |

## Kaçanlar

- **netprobe-chunk-size**, protocol.py:117: `` if chunk_size <= 0: `` → `` if chunk_size < 0: ``
- **gateway-negative-words**, src/sesli_asistan/gateway/core/search.py:100: `` if n < 0: `` → `` if n <= 0: ``
- **gateway-negative-words**, src/sesli_asistan/gateway/core/search.py:100: `` if n < 0: `` → `` if n < 1: ``
- **staj-greedy-seed**, greedy.py:35: `` if rng.random() < red_orani: `` → `` if rng.random() <= red_orani: ``
