# Görev kontrollerinin kalitesi

Her görevin doğru çözümü bilerek küçük küçük bozuldu ve kontrolün bunu fark edip etmediğine bakıldı (bkz. `benchmark/check_quality.py`). Model çağrılmadı.

**82 hatanın 79 tanesi yakalandı (%96).** Kaçanlar ya kontrolde bir boşluktur ya da davranışı değiştirmeyen bir farktır; hangisi olduğuna bir insan bakmalı.

| Görev | Yakalanan | Kaçan |
| --- | ---: | ---: |
| schedule-clear-count | 5/5 | 0 |
| dotenv-get-key-default | 4/5 | 1 |
| tenacity-stop-below-one | 2/2 | 0 |
| tomli-loads-bytes | 1/1 | 0 |
| semver-clean-non-string | 4/4 | 0 |
| minimist-numbers-off | 10/10 | 0 |
| mitt-once | 15/16 | 1 |
| dequal-invalid-dates | 4/4 | 0 |
| gohumanize-leading-space | 1/1 | 0 |
| uuid-contains | 11/11 | 0 |
| cast-yes-no | 9/9 | 0 |
| cli-remove-option | 13/14 | 1 |

## Kaçanlar

- **dotenv-get-key-default**, src/dotenv/main.py:140: `` env = DotEnv(dotenv_path, verbose=True, encoding=encoding) `` → `` env = DotEnv(dotenv_path, verbose=False, encoding=encoding) ``
- **mitt-once**, src/index.ts:29: `` once<Key extends keyof Events>(type: Key, handler: Handler<Events[Key]>): void; `` → satır silindi
- **cli-remove-option**, src/main/java/org/apache/commons/cli/Options.java:306: `` optionGroups.remove(option.getKey()); `` → satır silindi
