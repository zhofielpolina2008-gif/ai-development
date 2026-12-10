# ПР11. Перевірка журналу, кешу та бюджету

Перевірено локальні сценарії з mock і сценарій зі справжньою моделлю Gemini.

## Сценарії

Основні налаштування mock: до 3 спроб, одночасно до 2, кеш із TTL 3600 с, денний бюджет 1 $. Для окремих перевірок нижче змінювали швидкість, ліміт і частоту збоїв. Вартість mock умовна, за навчальними цінами 0,30 $ за мільйон вхідних і 2,50 $ за мільйон вихідних токенів.

| № | Налаштування і перевірка | Результат |
| --- | --- | --- |
| 1 | Одна чернетка d01 через mock | За X-Request-ID `4a944ac078734cca8511652e77a1fdd4` знайдено створення, HTTP-запит, промах кешу, спробу й завершення. Вартість 0,000365 $. |
| 2 | Частота збою 0,6, послідовність двох збоїв і успіху | Чернетка `241cfeb39c`: спроби 1 і 2 невдалі, 3 успішна. У журналі WARNING на повторах. Разом 0,000497 $. |
| 3 | Пошук ключа, імен, номера замовлення 10412, уривків звернень | Перевірені журнали не містять цих даних; клієнт позначений хешем. |
| 4 | 15 замовлень, FAILURE_RATE=0,5, unavailable; окремо auth=1 | 14 готових, 1 остаточний збій; 27 спроб, з них 13 unavailable. Із 9 невдалих перших спроб врятовано 8, на другій — 6. Невдалі спроби коштували 0,001280 $. Auth: одна спроба. |
| 5 | 5 швидких запитів, 2 із MOCK_FIRST_DELAY_MS=3000 | Медіана 0,046 с, p95 3,011 с. У найповільнішому записі first_token 3,009 с, queue 0,000 с. |
| 6 | Одночасність 1; 6 замовлень групами по 3 | Найдовша черга 0,285 с, найбільший час провайдера 0,135 с. Сторінка має стан «у черзі». |
| 7 | CACHE_ENABLED=0, 20 замовлень, seed 1 | 20 звертань до mock, усі завершилися. |
| 8 | CACHE_ENABLED=1, той самий потік | 8 звертань до mock, 12 влучань. Деталі в таблиці порівняння. |
| 9 | Пʼять одночасних замовлень, порожній кеш | 5 звертань до mock. Кеш заповнюється після завершення чернетки, тому всі одночасні запити отримали промах. |
| 10 | У Chrome створено чернетку, знову створено та натиснуто «Повторити» | Друге створення з кешу, вартість 0. «Повторити» передає fresh=true, у журналі bypass; нова чернетка платна. Ручна правка зберігається, якщо відмовитися від повтору. |
| 11 | Змінено інструкцію та версію у тестовому процесі | `drafts-0df2e2e41cb3` → `drafts-94fa08b99ff1`. Новий ключ і промах кешу, вихідна інструкція проєкту збережена. |
| 12 | CACHE_TTL_SECONDS=20; пауза 20,2 с | Початковий запис спрацював до завершення TTL. Після паузи — miss. |
| 13 | Бюджет 0,008 $, WARN_AT=0,8, max_tokens=200 | Перше попередження після витрати 0,006577 $. Генерація ще тривала; у журналі budget.warning. |
| 14 | Замовлення до відмови за тим самим бюджетом | Витрачено 0,007308 $, залишок 0,000692 $ замалий для резерву нової спроби. Подія error виду budget, відновлення 2026-12-11T00:00:00+00:00. Влучання в кеш після відмови працює. |
| 15 | Новий процес із тим самим файлом бюджету | Витрачена сума 0,007308 $ збережена, нова платна спроба відхилена. |
| 16 | Два одночасні замовлення із залишком на одну спробу | Одна чернетка готова, друга отримала budget. Ліміт не перевищено. |
| 17 | Справжня модель, fresh=true | Gemini: 10 повних відповідей із фактичним usage. |
| 18 | Обрив потоку та скасування після початку тексту | Оцінки 0,000124 $ і 0,000100 $; відповідні суми зараховано до бюджету. |
| 19 | Аналіз зібраних журналів | 1050 записів, 125 завершених спроб, 134 кінцевих станів чернеток. Усі розділи analyze.py відпрацювали. |

## Порівняння кешу

Обидва прогони: 20 замовлень, seed 1, однаковий набір фактів, початкова затримка mock 600 мс, між фрагментами 0 мс. Кеш перед кожним прогоном порожній.

| Показник | Без кешу | З кешем |
| --- | ---: | ---: |
| Звертань до провайдера | 20 | 8 |
| Влучань у кеш | 0 | 12 |
| Вхідних токенів | 4262 | 1708 |
| Вихідних токенів | 2124 | 846 |
| Вартість, $ | 0,006589 | 0,002627 |
| Медіана очікування чернетки, с | 0,807 | 0,285 |
| p95 очікування чернетки, с | 0,825 | 0,811 |
| Час усього прогону, с | 16,07 | 9,74 |

На цьому потоці кеш зменшив кількість викликів на 60 %, умовну вартість на 60,1 %, а час прогону на 39,4 %.

## Заміри справжньої моделі

Модель gemini-3.5-flash-lite. Тарифи Standard за мільйон токенів: вхід 0,30 $, вихід 2,50 $, кешований провайдером вхід 0,03 $. Вартість розрахована за цими цінами навіть для безкоштовного рівня. [Тарифи Gemini](https://ai.google.dev/gemini-api/docs/pricing).

Пробний запит check_env.py: перший фрагмент 0,67 с, разом 0,84 с, вхід 107, вихід 65, кешовано 0, вартість 0,000195 $.

У прогоні fresh=true, одна спроба на замовлення. Повторні виміри наведено в окремих рядках.

| № | Звернення | Вхід | Вихід | Кешовані провайдером | Разом, с | Вартість, $ | Стан |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | d03 | 267 | 164 | 0 | 0,784 | 0,000490 | done |
| 2 | d02 | 247 | 134 | 0 | 0,881 | 0,000409 | done |
| 3 | d02 | 247 | 126 | 0 | 0,666 | 0,000389 | done |
| 4 | d08 | 250 | 200 | 0 | 0,997 | 0,000575 | done |
| 5 | d04 | 327 | 233 | 0 | 0,850 | 0,000681 | done |
| 6 | d03 | 267 | 157 | 0 | 0,860 | 0,000473 | done |
| 7 | d07 | 249 | 173 | 0 | 0,782 | 0,000507 | done |
| 8 | d02 | 247 | 147 | 0 | 1,263 | 0,000442 | done |
| 9 | d05 | 234 | 130 | 0 | 0,787 | 0,000395 | done |
| 10 | d04 | 327 | 214 | 0 | 1,065 | 0,000633 | done |

Повних відповідей із фактичним usage — 10. Вхідних токенів 2662, вихідних 1678. Сума вартостей усіх спроб у журналі Gemini — 0,0049936 $.
Пробний запит check_env.py виконано окремо від застосунку, тому він не входить у його денний лічильник.

## Приклади записів журналу

Траса першої чернетки (HTTP, створення, завершена спроба):

```jsonl
{"ts":"2026-12-10T10:55:13.535+00:00","level":"INFO","logger":"app.jobs","event":"draft.created","request_id":"4a944ac078734cca8511652e77a1fdd4","draft_id":"e14ac827a967415abde047d5078fe568","client":"8ce4dd9768335e13","prompt_version":"drafts-0df2e2e41cb3","fresh":false}
{"ts":"2026-12-10T10:55:13.536+00:00","level":"INFO","logger":"app.gateway","event":"cache.lookup","request_id":"4a944ac078734cca8511652e77a1fdd4","draft_id":"e14ac827a967415abde047d5078fe568","client":"8ce4dd9768335e13","prompt_version":"drafts-0df2e2e41cb3","key":"d2cded41ab42fd4c8b732cd8e80e65082590cd59598ef8c57e666a35605df50d","action":"miss","provider":"mock","model":"mock-1","saved_cost":0.0}
{"ts":"2026-12-10T10:55:13.537+00:00","level":"INFO","logger":"app.gateway","event":"llm.start","request_id":"4a944ac078734cca8511652e77a1fdd4","draft_id":"e14ac827a967415abde047d5078fe568","client":"8ce4dd9768335e13","prompt_version":"drafts-0df2e2e41cb3","key":"d2cded41ab42fd4c8b732cd8e80e65082590cd59598ef8c57e666a35605df50d","attempt":1,"provider":"mock","model":"mock-1","fallback":false,"queue":0.0,"input_chars":928}
{"ts":"2026-12-10T10:55:13.538+00:00","level":"INFO","logger":"app.http","event":"http.request","request_id":"4a944ac078734cca8511652e77a1fdd4","method":"POST","path":"/api/drafts","status":202,"duration_ms":3.59}
{"ts":"2026-12-10T10:55:13.590+00:00","level":"INFO","logger":"app.gateway","event":"llm.attempt","request_id":"4a944ac078734cca8511652e77a1fdd4","draft_id":"e14ac827a967415abde047d5078fe568","client":"8ce4dd9768335e13","prompt_version":"drafts-0df2e2e41cb3","key":"d2cded41ab42fd4c8b732cd8e80e65082590cd59598ef8c57e666a35605df50d","attempt":1,"provider":"mock","model":"mock-1","fallback":false,"queue":0.0,"input_chars":928,"status":"done","error_kind":null,"first_token":0.0424,"duration":0.0452,"prompt_tokens":268,"completion_tokens":114,"cached_tokens":0,"cost":0.0003654,"cost_estimated":false}
{"ts":"2026-12-10T10:55:13.592+00:00","level":"INFO","logger":"app.jobs","event":"draft.finished","request_id":"4a944ac078734cca8511652e77a1fdd4","draft_id":"e14ac827a967415abde047d5078fe568","client":"8ce4dd9768335e13","prompt_version":"drafts-0df2e2e41cb3","status":"done","attempts":1,"provider":"mock","model":"mock-1","fallback":false,"cached":false,"fresh":false,"elapsed":{"first_token":0.045,"total":0.057},"cost":0.0003654,"cost_estimated":false,"error_kind":null,"prompt_tokens":268,"completion_tokens":114}
```

Три спроби однієї чернетки:

```jsonl
{"ts":"2026-12-10T10:55:14.111+00:00","level":"WARNING","logger":"app.gateway","event":"llm.attempt","request_id":"1fc7d5c26e0c4e7d8973c1cf513f9315","draft_id":"241cfeb39ca94cdea18b8c7d25782f01","client":"d5fe82513196ca97","prompt_version":"drafts-0df2e2e41cb3","key":"7f5c39f5effaa6f74f6ed1e3e4c3c4641162880625c4b3d7541364af5a4f05f3","attempt":1,"provider":"mock","model":"mock-1","fallback":false,"queue":0.0,"input_chars":705,"status":"failed","error_kind":"unavailable","first_token":null,"duration":0.0291,"prompt_tokens":325,"completion_tokens":0,"cached_tokens":0,"cost":9.75e-05,"cost_estimated":true}
{"ts":"2026-12-10T10:55:14.156+00:00","level":"WARNING","logger":"app.gateway","event":"llm.attempt","request_id":"1fc7d5c26e0c4e7d8973c1cf513f9315","draft_id":"241cfeb39ca94cdea18b8c7d25782f01","client":"d5fe82513196ca97","prompt_version":"drafts-0df2e2e41cb3","key":"7f5c39f5effaa6f74f6ed1e3e4c3c4641162880625c4b3d7541364af5a4f05f3","attempt":2,"provider":"mock","model":"mock-1","fallback":false,"queue":0.0,"input_chars":705,"status":"failed","error_kind":"unavailable","first_token":null,"duration":0.0292,"prompt_tokens":325,"completion_tokens":0,"cached_tokens":0,"cost":9.75e-05,"cost_estimated":true}
{"ts":"2026-12-10T10:55:14.203+00:00","level":"INFO","logger":"app.gateway","event":"llm.attempt","request_id":"1fc7d5c26e0c4e7d8973c1cf513f9315","draft_id":"241cfeb39ca94cdea18b8c7d25782f01","client":"d5fe82513196ca97","prompt_version":"drafts-0df2e2e41cb3","key":"7f5c39f5effaa6f74f6ed1e3e4c3c4641162880625c4b3d7541364af5a4f05f3","attempt":3,"provider":"mock","model":"mock-1","fallback":false,"queue":0.0,"input_chars":705,"status":"done","error_kind":null,"first_token":0.0296,"duration":0.033,"prompt_tokens":206,"completion_tokens":96,"cached_tokens":0,"cost":0.0003018,"cost_estimated":false}
```

Записи для повільного виклику, черги, обходу кешу, зміни версії, TTL, бюджету і обриву:

```jsonl
{"ts":"2026-12-10T11:30:15.010+00:00","level":"INFO","logger":"app.gateway","event":"llm.attempt","request_id":"3d372400cf3d46ee99410e5b55fbc987","draft_id":"60273608510c4d69a599cafeca1801cd","client":"feb402d0aeafad07","prompt_version":"drafts-0df2e2e41cb3","key":"d2cded41ab42fd4c8b732cd8e80e65082590cd59598ef8c57e666a35605df50d","attempt":1,"provider":"mock","model":"mock-1","fallback":false,"queue":0.0,"input_chars":928,"status":"done","error_kind":null,"first_token":3.0089,"duration":3.011,"prompt_tokens":268,"completion_tokens":114,"cached_tokens":0,"cost":0.0003654,"cost_estimated":false}
{"ts":"2026-12-10T11:30:18.921+00:00","level":"INFO","logger":"app.gateway","event":"llm.attempt","request_id":"4760852c4dc047f4b71a46eccc27854a","draft_id":"2edb28ec5269414b9d0399fee2467bac","client":"feb402d0aeafad07","prompt_version":"drafts-0df2e2e41cb3","key":"d2cded41ab42fd4c8b732cd8e80e65082590cd59598ef8c57e666a35605df50d","attempt":1,"provider":"mock","model":"mock-1","fallback":false,"queue":0.2852,"input_chars":928,"status":"done","error_kind":null,"first_token":0.1223,"duration":0.124,"prompt_tokens":268,"completion_tokens":114,"cached_tokens":0,"cost":0.0003654,"cost_estimated":false}
{"ts":"2026-12-10T10:57:51.840+00:00","level":"INFO","logger":"app.gateway","event":"cache.lookup","request_id":"1a6858baa53f41e49efc5336a2aa94be","draft_id":"3958d4ecfeaa4f0e9f035661fa5c23e4","client":"7b4d1d1c49e7d956","prompt_version":"drafts-0df2e2e41cb3","key":"d2cded41ab42fd4c8b732cd8e80e65082590cd59598ef8c57e666a35605df50d","action":"bypass","provider":"mock","model":"mock-1","saved_cost":0.0}
{"ts":"2026-12-10T11:31:37.289+00:00","level":"INFO","logger":"app.gateway","event":"cache.lookup","request_id":"d9978626b35142f3ab5720030fb25b8e","draft_id":"8209eb2a7c7b480c9768dc9f92d53fc1","client":"c9e35a9ca6f6982b","prompt_version":"drafts-94fa08b99ff1","key":"64362dcec57aa342ae10e069d3b6debde49d51de52f43413e925de3558bac2d2","action":"miss","provider":"mock","model":"mock-1","saved_cost":0.0}
{"ts":"2026-12-10T11:30:39.162+00:00","level":"INFO","logger":"app.gateway","event":"cache.lookup","request_id":"0b2312b1a9544449972ccb2b673e08ac","draft_id":"7fa607ea652b4a4aa36f2d79721ccb6c","client":"feb402d0aeafad07","prompt_version":"drafts-0df2e2e41cb3","key":"068c5f6cb9f39ed6fbe7476c643985e69ece787b688a41cb2d8a6b56e7644620","action":"miss","provider":"mock","model":"mock-1","saved_cost":0.0}
{"ts":"2026-12-10T11:30:39.527+00:00","level":"WARNING","logger":"app.gateway","event":"budget.warning","request_id":"972b11f8833346d0acc2fe7819c77806","draft_id":"c91131310ce44b8b87fa7c352868722f","client":"feb402d0aeafad07","prompt_version":"drafts-0df2e2e41cb3","key":"d716a43eb331d1f6a856435d4ff9a519441d9ba0714494252f641e509ea3d351","spent":0.0065772,"limit":0.008,"warning":true}
{"ts":"2026-12-10T11:30:39.577+00:00","level":"WARNING","logger":"app.gateway","event":"budget.denied","request_id":"23f267f363934cefa00b6b76f36651ac","draft_id":"d49817bc9cb945fa98d308c8ad961f24","client":"feb402d0aeafad07","prompt_version":"drafts-0df2e2e41cb3","key":"d716a43eb331d1f6a856435d4ff9a519441d9ba0714494252f641e509ea3d351","attempt":1,"provider":"mock","model":"mock-1","spent":0.007308,"limit":0.008,"resets_at":"2026-12-11T00:00:00+00:00"}
{"ts":"2026-12-10T11:30:40.407+00:00","level":"WARNING","logger":"app.gateway","event":"budget.denied","request_id":"92e5ea16b706466b8fda9fc4228c0b8d","draft_id":"88dcc52080c642e49f56dec2988df280","client":"feb402d0aeafad07","prompt_version":"drafts-0df2e2e41cb3","key":"d716a43eb331d1f6a856435d4ff9a519441d9ba0714494252f641e509ea3d351","attempt":1,"provider":"mock","model":"mock-1","spent":0.007308,"limit":0.008,"resets_at":"2026-12-11T00:00:00+00:00"}
{"ts":"2026-12-10T10:55:14.625+00:00","level":"WARNING","logger":"app.gateway","event":"budget.denied","request_id":"85c5c58740ab427c8d98e181e3f31240","draft_id":"556a4afeb87e4e4ca490ddad5005fcef","client":"d5fe82513196ca97","prompt_version":"drafts-0df2e2e41cb3","key":"d2cded41ab42fd4c8b732cd8e80e65082590cd59598ef8c57e666a35605df50d","attempt":1,"provider":"mock","model":"mock-1","spent":0.0063074,"limit":0.006407345,"resets_at":"2026-12-11T00:00:00+00:00"}
{"ts":"2026-12-10T10:55:14.308+00:00","level":"WARNING","logger":"app.gateway","event":"llm.attempt","request_id":"b3743a533a3c4517b0bd3127cdc3ee73","draft_id":"25df9d096aa943008c9c876fa5285b1e","client":"d5fe82513196ca97","prompt_version":"drafts-0df2e2e41cb3","key":"4a0bdb73a6b0cf3d2f9bb6df7f67fd6e15ec6ccee54a0b55e762a778b11c106f","attempt":1,"provider":"mock","model":"mock-1","fallback":false,"queue":0.0,"input_chars":713,"status":"failed","error_kind":"unavailable","first_token":0.0338,"duration":0.0342,"prompt_tokens":329,"completion_tokens":10,"cached_tokens":0,"cost":0.0001237,"cost_estimated":true}
{"ts":"2026-12-10T10:55:14.594+00:00","level":"WARNING","logger":"app.gateway","event":"llm.attempt","request_id":"ba6ce65993d94355a0c92b1f25f805c1","draft_id":"2e236b8f7afa460eb7e77f11163cf222","client":"d5fe82513196ca97","prompt_version":"drafts-0df2e2e41cb3","key":"f49fe653dd2816ca50c18ad57816742b482197eac8d9c82520e628edfaa61e91","attempt":1,"provider":"mock","model":"mock-1","fallback":false,"queue":0.0,"input_chars":624,"status":"cancelled","error_kind":"cancelled","first_token":0.0286,"duration":0.0614,"prompt_tokens":284,"completion_tokens":6,"cached_tokens":0,"cost":0.0001002,"cost_estimated":true}
{"ts":"2026-12-10T11:38:39.166+00:00","level":"INFO","logger":"app.gateway","event":"llm.attempt","request_id":"0f3acb3e07f44d6a886961c036b4153c","draft_id":"d0cc19b9f4e847088b82304419b9d043","client":"ab5e65afed98b83c","prompt_version":"drafts-0df2e2e41cb3","key":"710a474bbdb8499ef208ef247bce6c71748567c640d65356816d7c60538e0fe9","attempt":1,"provider":"openai","model":"gemini-3.5-flash-lite","fallback":false,"queue":0.0,"input_chars":713,"status":"done","error_kind":null,"first_token":0.4084,"duration":0.7701,"prompt_tokens":267,"completion_tokens":164,"cached_tokens":0,"cost":0.0004901,"cost_estimated":false}
```

## Висновки

- У вибраних прогонах зафіксовано 1050 записів. З них 125 записів спроб. Якщо десять операторів замовлятимуть по 20 чернеток за день із таким самим потоком, як у прогоні з кешем, можна очікувати близько 1340 записів. Окремі фрагменти тексту журнал не записує.
- Журнал зберігає ID HTTP-запиту, ID чернетки, хеш клієнта, версію prompt, модель, час, токени й вартість. Текст звернення, факти та ключ у ньому відсутні. Фонові записи отримують той самий ID через metadata.
- Ключ кешу залежить від провайдера, моделі, версії prompt, повідомлень, температури та max_tokens. Версія утворюється з хешу системної інструкції. Одночасні однакові промахи виконуються окремо. Тому реальна економія залежить від того, скільки звернень повторюється вже після їх завершення.
- Перед спробою резервується приблизна верхня вартість входу й максимальної відповіді. Після спроби резерв замінюється фактичною вартістю або оцінкою, якщо usage відсутній. Резерв записується у файл, що запобігає повторному використанню тих самих коштів після перезапуску. Кешована чернетка не витрачає бюджет.
- За всіма зібраними записами невдалі перші спроби були у 16 чернеток, 11 з них зрештою завершилися. Найчастіший вид збою — unavailable. Найдорожча чернетка коштувала 0,000681 $. Витрати mock у навчальних прогонах становили 0,033990 $, розрахована вартість Gemini за його записами — 0,0049936 $.
- Найдовша спроба серед зібраних записів тривала 3,011 с (модель mock-1, стан done). Окремий прогін із затримкою 3 с показав, що основне очікування було до першого фрагмента.
- Сценарій одночасних замовлень найслабший за економією кешу. Для звичайних повторів кеш працює, а для одночасних промахів знадобилася б окрема синхронізація. Бюджет при цьому контролюється резервуванням.
