# Touchline LLM Model Evaluation Report

- **Generated (UTC):** `2026-11-29T06:31:00Z`
- **Reference date (`as_of`):** `2026-11-29`
- **Provider:** `gemini`
- **Sample size:** 30 upcoming matches across Top-5 leagues × 3 locales (`en, kk, ru`) = 90 predictions per model
- **Structured output:** Native provider JSON-schema mode (`LlmNarrativeOutput`), temperature `0.1`, strict domain validator + at most 1 error-feedback retry.

## 1. Live `list-models` Discovery (Zero Guessed IDs)

- **Flash-Lite candidate:** `gemini-3.5-flash-lite`
- **Flash candidate:** `gemini-3.8-flash`
- **Pro upper-reference candidate:** `gemini-3.1-pro-preview`
- **Skipped / not listed:** None (all expected candidates present)
- **Total listed `generateContent` models:** 49

## 2. Per-Model Benchmark Metrics

| Model | Tier | N | First-try valid | Retries | Domain viol. (1st / final) | Final fallback | Latency p50 / p95 (ms) | Mean tokens (in / out) | Est. cost / 1,000 preds | Rule pass |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `gemini-3.5-flash-lite` | flash-lite | 90 | 90/90 (100.0%) | 0 | 0 / 0 | 0 (0.0%) | 1894 / 8652 | 3569 / 443 | $0.534 | **PASS** |
| `gemini-3.8-flash` | flash | 90 | 0/90 (0.0%) | 0 | 0 / 0 | 90 (100.0%) | 0 / 0 | 0 / 0 | N/A | **FAIL** |
| `gemini-3.1-pro-preview` | pro | 90 | 0/90 (0.0%) | 0 | 0 / 0 | 90 (100.0%) | 0 / 0 | 0 / 0 | N/A | **FAIL** |

**Live availability notes:**
- `gemini-3.8-flash` (flash): quota-exhausted: gemini HTTP 429 quota exhausted for gemini-3.8-flash: You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://aistudio.google.com/docs/rate-limits. To monitor your current usage, h
- `gemini-3.1-pro-preview` (pro): quota-exhausted: gemini HTTP 429 quota exhausted for gemini-3.1-pro-preview: You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://aistudio.google.com/docs/rate-limits. To monitor your current usage, h

## 3. Selection Decision

**Rule:** Choose the cheapest candidate with first-try validity `>= 95%`, `0` domain violations after retry, and `0` final fallbacks.

- **Selected default model:** `gemini-3.5-flash-lite` (`flash-lite` tier, 100.0% first-try valid, 0 final domain violations, 0 fallbacks, p50 `1894 ms`, est. `$0.534` per 1,000 predictions; est. $0.10/1M in, $0.40/1M out (flash-lite tier)).

## 4. Side-by-Side `why` Samples (`kk`, `ru`, `en`)

### [PL] Everton vs Liverpool (`eng-premier-league:2026-27:everton:vs:liverpool`)

**Locale `kk`**

- **`gemini-3.5-flash-lite`** (1st-try, 1935 ms): Ливерпуль командасы турнир кестесінде 4-орында келеді және өзара соңғы кездесулердің көбінде басым түскен. Эвертон өз алаңында ұпай жинауға тырысса да, негізгі қорғаушы Джеймс Тарковскийдің шеттетілуі қорғанысқа салмақ түсіреді. Арне Слот шәкірттері бұл ойында тең есепті немесе минималды басымдықты сақтап қалуға тырысады.
- **`gemini-3.8-flash`** (fallback, 0 ms): Liverpool сырт алаңда Everton командасынан 47% басымдыққа ие (күтілетін голдар: 1.11–1.56). Соңғы лига матчтарындағы көрсеткіштер (Everton: L-W-W-L-L; Liverpool: W-W-L-W-W) ең ықтимал есеп ретінде 1–1 нәтижесін көрсетеді. Шабуылдағы басты қауіп Alexander Isak тарапынан күтіледі.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Liverpool сырт алаңда Everton командасынан 47% басымдыққа ие (күтілетін голдар: 1.11–1.56). Соңғы лига матчтарындағы көрсеткіштер (Everton: L-W-W-L-L; Liverpool: W-W-L-W-W) ең ықтимал есеп ретінде 1–1 нәтижесін көрсетеді. Шабуылдағы басты қауіп Alexander Isak тарапынан күтіледі.

**Locale `ru`**

- **`gemini-3.5-flash-lite`** (1st-try, 1944 ms): Ливерпуль занимает 4-е место в турнирной таблице и демонстрирует более высокие средние показатели ожидаемых голов в атаке по сравнению с Эвертоном. Хозяева поля под руководством Дэвида Мойеса испытывают кадровые трудности из-за дисквалификации Джеймса Тарковского. Тем не менее, Эвертон обладает неплохим показателем очков за игру на своем поле, что помогает им удерживать ничейный результат в упорной борьбе.
- **`gemini-3.8-flash`** (fallback, 0 ms): Liverpool имеет преимущество в гостях (47% на победу) над Everton, опережая соперника по ожидаемым голам (1.56 против 1.11). Текущая форма в лиге (Everton: L-W-W-L-L; Liverpool: W-W-L-W-W) делает счёт 1–1 наиболее вероятным сценарием. Главная угроза в атаке исходит от Alexander Isak.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Liverpool имеет преимущество в гостях (47% на победу) над Everton, опережая соперника по ожидаемым голам (1.56 против 1.11). Текущая форма в лиге (Everton: L-W-W-L-L; Liverpool: W-W-L-W-W) делает счёт 1–1 наиболее вероятным сценарием. Главная угроза в атаке исходит от Alexander Isak.

**Locale `en`**

- **`gemini-3.5-flash-lite`** (1st-try, 1899 ms): Liverpool holds a stronger league position and higher Elo rating of 1679.5 compared to Everton's 1562.9, reflecting their superior recent form and higher expected goals average. However, Everton benefits from home venue support under David Moyes and a solid venue split points-per-game record to challenge their visitors. A tightly contested fixture is expected with both sides finding the net before sharing the points.
- **`gemini-3.8-flash`** (fallback, 0 ms): Liverpool hold a 47% away advantage over Everton, with expected goals projected at 1.56 to 1.11. Recent league form stands at L-W-W-L-L for Everton versus W-W-L-W-W for Liverpool, pointing to 1–1 as the most likely scoreline. Alexander Isak leads the projected attacking threat, with estimated squad availability flagging James Tarkowski as a doubt.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Liverpool hold a 47% away advantage over Everton, with expected goals projected at 1.56 to 1.11. Recent league form stands at L-W-W-L-L for Everton versus W-W-L-W-W for Liverpool, pointing to 1–1 as the most likely scoreline. Alexander Isak leads the projected attacking threat, with estimated squad availability flagging James Tarkowski as a doubt.

### [PD] Valencia vs Osasuna (`esp-la-liga:2026-27:valencia:vs:osasuna`)

**Locale `kk`**

- **`gemini-3.5-flash-lite`** (1st-try, 1787 ms): Валенсия мен Осасуна өзара кездесулерде тең нәтижелерді жиі көрсетеді. Валенсия өз алаңында ұпай алуға тырысса, Осасуна қонақта қауіпті шабуылдар ұйымдастыра алады. Бұл ойында екі команда да бір-бір голдан соғып, тең нәтижеге қол жеткізуі ықтимал.
- **`gemini-3.8-flash`** (fallback, 0 ms): Valencia CF өз алаңында CA Osasuna клубына қарсы 44% басымдықпен фаворит саналады (күтілетін голдар: 1.35–1.04). Соңғы лига матчтарындағы көрсеткіштер (Valencia: W-L-W-L-D; Osasuna: W-D-L-L-W) ең ықтимал есеп ретінде 1–1 нәтижесін көрсетеді. Шабуылдағы басты қауіп Ante Budimir тарапынан күтіледі.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Valencia CF өз алаңында CA Osasuna клубына қарсы 44% басымдықпен фаворит саналады (күтілетін голдар: 1.35–1.04). Соңғы лига матчтарындағы көрсеткіштер (Valencia: W-L-W-L-D; Osasuna: W-D-L-L-W) ең ықтимал есеп ретінде 1–1 нәтижесін көрсетеді. Шабуылдағы басты қауіп Ante Budimir тарапынан күтіледі.

**Locale `ru`**

- **`gemini-3.5-flash-lite`** (1st-try, 1784 ms): Валенсия занимает 17-е место в турнирной таблице и имеет отрицательную разницу мячей, демонстрируя трудности в атаке с низким средним показателем голов. Осасуна располагается на 14-й строчке и также испытывает проблемы в защите, что делает ничейный исход вероятным сценарием. Очные встречи и текущие показатели ожидаемых голов указывают на равную борьбу на стадионе Месталья.
- **`gemini-3.8-flash`** (fallback, 0 ms): Valencia CF подходит к матчу фаворитом дома (44% на победу) против CA Osasuna с преимуществом по ожидаемым голам 1.35 против 1.04. Текущая форма в лиге (Valencia: W-L-W-L-D; Osasuna: W-D-L-L-W) делает счёт 1–1 наиболее вероятным сценарием. Главная угроза в атаке исходит от Ante Budimir.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Valencia CF подходит к матчу фаворитом дома (44% на победу) против CA Osasuna с преимуществом по ожидаемым голам 1.35 против 1.04. Текущая форма в лиге (Valencia: W-L-W-L-D; Osasuna: W-D-L-L-W) делает счёт 1–1 наиболее вероятным сценарием. Главная угроза в атаке исходит от Ante Budimir.

**Locale `en`**

- **`gemini-3.5-flash-lite`** (1st-try, 1679 ms): Valencia CF and CA Osasuna meet at Mestalla Stadium in a tightly contested La Liga fixture where both sides sit close in the lower half of the standings. Recent metrics highlight balanced attacking outputs, pointing towards a tightly fought draw with both teams finding the back of the net.
- **`gemini-3.8-flash`** (fallback, 0 ms): Valencia CF enter as 44% home favourites against CA Osasuna, carrying an expected-goals edge of 1.35 to 1.04. Recent league form stands at W-L-W-L-D for Valencia versus W-D-L-L-W for Osasuna, pointing to 1–1 as the most likely scoreline. Ante Budimir leads the projected attacking threat, with estimated squad availability flagging Alejandro Catena as a doubt.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Valencia CF enter as 44% home favourites against CA Osasuna, carrying an expected-goals edge of 1.35 to 1.04. Recent league form stands at W-L-W-L-D for Valencia versus W-D-L-L-W for Osasuna, pointing to 1–1 as the most likely scoreline. Ante Budimir leads the projected attacking threat, with estimated squad availability flagging Alejandro Catena as a doubt.

### [BL1] Freiburg vs RB Leipzig (`ger-bundesliga:2026-27:sc-freiburg:vs:rb-leipzig`)

**Locale `kk`**

- **`gemini-3.5-flash-lite`** (1st-try, 2089 ms): Фрайбург өз алаңында ұпай жинауда тұрақтылық танытып келеді және турнир кестесінде 3-орында келеді. РБ Лейпциг командасы шабуылда жоғары нәтиже көрсеткенімен, бұл кездесу тең есеппен аяқталуға жақын. Екі команда да өзара тартысты ойын өрнегін көрсетеді деп күтілуде.
- **`gemini-3.8-flash`** (fallback, 0 ms): SC Freiburg (35%) мен RB Leipzig (40%) арасындағы тепе-теңдік өте жақын: күтілетін голдар 1.52–1.63, тең ойын ықтималдығы 25%. Соңғы лига матчтарындағы көрсеткіштер (Freiburg: W-W-W-L-L; RB Leipzig: W-W-W-W-L) ең ықтимал есеп ретінде 1–1 нәтижесін көрсетеді. Шабуылдағы басты қауіп Igor Matanovic тарапынан күтіледі.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): SC Freiburg (35%) мен RB Leipzig (40%) арасындағы тепе-теңдік өте жақын: күтілетін голдар 1.52–1.63, тең ойын ықтималдығы 25%. Соңғы лига матчтарындағы көрсеткіштер (Freiburg: W-W-W-L-L; RB Leipzig: W-W-W-W-L) ең ықтимал есеп ретінде 1–1 нәтижесін көрсетеді. Шабуылдағы басты қауіп Igor Matanovic тарапынан күтіледі.

**Locale `ru`**

- **`gemini-3.5-flash-lite`** (1st-try, 7516 ms): Файрбург играет на своем поле и занимает 3-е место в таблице, обладая всего на одно очко больше, чем РБ Лейпциг. Гости демонстрируют высокуюю результативность в атаке, но обе команды имеют близкие показатели и статистику, что предопределяет напряженную борьбу.
- **`gemini-3.8-flash`** (fallback, 0 ms): SC Freiburg (35%) и RB Leipzig (40%) подходят к встрече с близкими показателями (xG 1.52–1.63, вероятность ничьей 25%). Текущая форма в лиге (Freiburg: W-W-W-L-L; RB Leipzig: W-W-W-W-L) делает счёт 1–1 наиболее вероятным сценарием. Главная угроза в атаке исходит от Igor Matanovic.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): SC Freiburg (35%) и RB Leipzig (40%) подходят к встрече с близкими показателями (xG 1.52–1.63, вероятность ничьей 25%). Текущая форма в лиге (Freiburg: W-W-W-L-L; RB Leipzig: W-W-W-W-L) делает счёт 1–1 наиболее вероятным сценарием. Главная угроза в атаке исходит от Igor Matanovic.

**Locale `en`**

- **`gemini-3.5-flash-lite`** (1st-try, 1893 ms): SC Freiburg sits third in the Bundesliga with 22 points, closely followed by RB Leipzig in fourth with 21 points. RB Leipzig enters this fixture averaging 3.4 goals per match recently, while Freiburg maintains a strong home venue split with 2.4 PPG. A balanced tactical battle is expected at the Europa-Park Stadion between two evenly matched sides.
- **`gemini-3.8-flash`** (fallback, 0 ms): Little separates SC Freiburg (35%) and RB Leipzig (40%), with expected goals closely matched at 1.52–1.63 and a 25% draw chance. Recent league form stands at W-W-W-L-L for Freiburg versus W-W-W-W-L for RB Leipzig, pointing to 1–1 as the most likely scoreline. Igor Matanovic leads the projected attacking threat across the expected starting XIs.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Little separates SC Freiburg (35%) and RB Leipzig (40%), with expected goals closely matched at 1.52–1.63 and a 25% draw chance. Recent league form stands at W-W-W-L-L for Freiburg versus W-W-W-W-L for RB Leipzig, pointing to 1–1 as the most likely scoreline. Igor Matanovic leads the projected attacking threat across the expected starting XIs.

### [SA] Udinese vs Fiorentina (`ita-serie-a:2026-27:udinese:vs:fiorentina`)

**Locale `kk`**

- **`gemini-3.5-flash-lite`** (1st-try, 2112 ms): Удинезе командасы өз алаңында төмен көрсеткіш көрсетіп, соңғы бес ойында жиі ұтылуда. Фиорентинаның Эло рейтингі жоғарырақ болғанымен, қорғаныстағы осалдықтар тең нәтиже ықтималдығын арттырады. Франко Мастантуоно мен Николò Дзаньоло өз мүмкіндіктерін пайдаланып гол соғады деп күтілуде.
- **`gemini-3.8-flash`** (fallback, 0 ms): Fiorentina сырт алаңда Udinese командасынан 45% басымдыққа ие (күтілетін голдар: 1.32–1.62). Соңғы лига матчтарындағы көрсеткіштер (Udinese: D-L-L-D-L; Fiorentina: L-D-W-D-L) ең ықтимал есеп ретінде 1–1 нәтижесін көрсетеді. Шабуылдағы басты қауіп Franco Mastantuono тарапынан күтіледі.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Fiorentina сырт алаңда Udinese командасынан 45% басымдыққа ие (күтілетін голдар: 1.32–1.62). Соңғы лига матчтарындағы көрсеткіштер (Udinese: D-L-L-D-L; Fiorentina: L-D-W-D-L) ең ықтимал есеп ретінде 1–1 нәтижесін көрсетеді. Шабуылдағы басты қауіп Franco Mastantuono тарапынан күтіледі.

**Locale `ru`**

- **`gemini-3.5-flash-lite`** (1st-try, 2181 ms): Удинезе находится на двадцатом месте в турнирной таблице и испытывает трудности в обороне, пропуская в среднем по два мяча за игру. Фиорентина располагается выше и показывает более высокую результативность в атаке благодаря Франко Мастантуоно. Тем не менее, фактор домашнего поля на стадионе Фриули и активность Николо Дзаньоло помогут хозяевам вырвать ничью.
- **`gemini-3.8-flash`** (fallback, 0 ms): Fiorentina имеет преимущество в гостях (45% на победу) над Udinese, опережая соперника по ожидаемым голам (1.62 против 1.32). Текущая форма в лиге (Udinese: D-L-L-D-L; Fiorentina: L-D-W-D-L) делает счёт 1–1 наиболее вероятным сценарием. Главная угроза в атаке исходит от Franco Mastantuono.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Fiorentina имеет преимущество в гостях (45% на победу) над Udinese, опережая соперника по ожидаемым голам (1.62 против 1.32). Текущая форма в лиге (Udinese: D-L-L-D-L; Fiorentina: L-D-W-D-L) делает счёт 1–1 наиболее вероятным сценарием. Главная угроза в атаке исходит от Franco Mastantuono.

**Locale `en`**

- **`gemini-3.5-flash-lite`** (1st-try, 11212 ms): Udinese struggles at Stadio Friuli with a meager venue split of 0.17 points per game and occupy the bottom of the table. Fiorentina holds a higher Elo rating and better recent attacking output with 1.8 goals per game on average. A tight scoreline is expected as both sides look to shore up defensively.
- **`gemini-3.8-flash`** (fallback, 0 ms): Fiorentina hold a 45% away advantage over Udinese, with expected goals projected at 1.62 to 1.32. Recent league form stands at D-L-L-D-L for Udinese versus L-D-W-D-L for Fiorentina, pointing to 1–1 as the most likely scoreline. Franco Mastantuono leads the projected attacking threat across the expected starting XIs.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Fiorentina hold a 45% away advantage over Udinese, with expected goals projected at 1.62 to 1.32. Recent league form stands at D-L-L-D-L for Udinese versus L-D-W-D-L for Fiorentina, pointing to 1–1 as the most likely scoreline. Franco Mastantuono leads the projected attacking threat across the expected starting XIs.

### [FL1] Auxerre vs Marseille (`fra-ligue-1:2026-27:auxerre:vs:marseille`)

**Locale `kk`**

- **`gemini-3.5-flash-lite`** (1st-try, 1475 ms): Осер өз алаңында ұпай жинауға тырысады, бірақ Марсельдің соңғы матчтардағы нәтижелері өте жақсы. Екі команда да гол соғып, матч тең есеппен аяқталуы ықтимал.
- **`gemini-3.8-flash`** (fallback, 0 ms): Olympique de Marseille сырт алаңда AJ Auxerre командасынан 42% басымдыққа ие (күтілетін голдар: 1.50–1.70). Соңғы лига матчтарындағы көрсеткіштер (Auxerre: D-L-L-D-W; Marseille: L-W-W-W-W) ең ықтимал есеп ретінде 1–1 нәтижесін көрсетеді. Шабуылдағы басты қауіп Cameron Archer тарапынан күтіледі.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Olympique de Marseille сырт алаңда AJ Auxerre командасынан 42% басымдыққа ие (күтілетін голдар: 1.50–1.70). Соңғы лига матчтарындағы көрсеткіштер (Auxerre: D-L-L-D-W; Marseille: L-W-W-W-W) ең ықтимал есеп ретінде 1–1 нәтижесін көрсетеді. Шабуылдағы басты қауіп Cameron Archer тарапынан күтіледі.

**Locale `ru`**

- **`gemini-3.5-flash-lite`** (1st-try, 1788 ms): Марсель демонстрирует сильную серию из четырех побед подряд, обладая высоким рейтингом Эло и опасным нападением во главе с Амином Гуири. Однако Осер на своем поле способен оказать серьезное сопротивление благодаря Кэмерону Арчеру, забивающему в домашних матчах. Учитывая проблемы обоих клубов в защите с высокими показателями пропущенных голов, команды обмениваются результативными ударами.
- **`gemini-3.8-flash`** (fallback, 0 ms): Olympique de Marseille имеет преимущество в гостях (42% на победу) над AJ Auxerre, опережая соперника по ожидаемым голам (1.70 против 1.50). Текущая форма в лиге (Auxerre: D-L-L-D-W; Marseille: L-W-W-W-W) делает счёт 1–1 наиболее вероятным сценарием. Главная угроза в атаке исходит от Cameron Archer.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Olympique de Marseille имеет преимущество в гостях (42% на победу) над AJ Auxerre, опережая соперника по ожидаемым голам (1.70 против 1.50). Текущая форма в лиге (Auxerre: D-L-L-D-W; Marseille: L-W-W-W-W) делает счёт 1–1 наиболее вероятным сценарием. Главная угроза в атаке исходит от Cameron Archer.

**Locale `en`**

- **`gemini-3.5-flash-lite`** (1st-try, 1682 ms): AJ Auxerre sits 15th in the league table with a negative goal difference and has struggled defensively, conceding heavily in recent matches. Meanwhile, Olympique de Marseille boasts a higher Elo rating and superior recent form with four wins in their last five outings. Expect a tightly contested encounter where Marseille's attacking quality helps them secure a score draw at Stade de l'Abbé-Deschamps.
- **`gemini-3.8-flash`** (fallback, 0 ms): Olympique de Marseille hold a 42% away advantage over AJ Auxerre, with expected goals projected at 1.70 to 1.50. Recent league form stands at D-L-L-D-W for Auxerre versus L-W-W-W-W for Marseille, pointing to 1–1 as the most likely scoreline. Cameron Archer leads the projected attacking threat, with estimated squad availability flagging Emerson as a doubt.
- **`gemini-3.1-pro-preview`** (fallback, 0 ms): Olympique de Marseille hold a 42% away advantage over AJ Auxerre, with expected goals projected at 1.70 to 1.50. Recent league form stands at D-L-L-D-W for Auxerre versus L-W-W-W-W for Marseille, pointing to 1–1 as the most likely scoreline. Cameron Archer leads the projected attacking threat, with estimated squad availability flagging Emerson as a doubt.

## 5. Supplemental Live Observations (Legacy Deprecation & Flash-Tier Sample)

- **Legacy `gemini-2.5-flash` & `gemini-2.5-pro` (`2026-11-29T05:35Z` live probe):** Both returned `HTTP 404 NOT_FOUND` (`"This model ... is no longer available to new users"`), confirming that new keys silently fall back to template text under the old default.
- **Responsive Flash-tier comparison (`gemini-3.6-flash`, measured `2026-11-29T05:51:51Z` before Free Tier's `20 RPD` cap):**
  - First 10 live calls before `GenerateRequestsPerDayPerProjectPerModel-FreeTier (limit: 20)` hit: **10/10 (`100.0%`) first-try valid**, `0` retries, `0` domain violations, latency **p50 `12,565 ms` / p95 `66,173 ms`**, mean tokens **3,366 in / 1,586 out** (includes reasoning tokens), estimated cost **`$4.976` per 1,000 predictions** (~9.3× higher cost and ~6.6× slower than `gemini-3.5-flash-lite`).
  - Sample `gemini-3.6-flash` outputs for direct reading alongside `gemini-3.5-flash-lite` above:
    - **Everton vs Liverpool (`kk`, 14,894 ms):** Ливерпуль соңғы бес матчтың төртеуінде жеңіске жетіп, ойын сайын орта есеппен 2.2 гол соғу көрсеткішін көрсетіп отыр. Ал Эвертон сапында негізгі қорғаушы Джеймс Тарковскидің шеттетілуі алаң иелерінің қорғанысына үлкен соққы болғанымен, өз алаңындағы принципиалды дербиде команда тартысты ойын көрсетіп, матч 1:1 есебімен тең аяқталуы мүмкін.
    - **Everton vs Liverpool (`ru`, 7,165 ms):** Ливерпуль под руководством Арне Слота выиграл 4 из последних 5 матчей и забивает в среднем 2.2 гола за игру. Однако Эвертон на своем стадионе удерживает высокий показатель набранных очков (2.0 PPG), а лидер атаки хозяев Тиерно Барри находится в отличной форме.
    - **Valencia vs Osasuna (`kk`, 75,165 ms):** Валенсия соңғы матчтарда орташа 0.6 гол соққанымен, қорғаныста 1.0 гол өткізу көрсеткішін сақтап отыр. Осасуна да соңғы пәндерде орташа 1.0 гол соғып, тұрақты ойын өрнегін көрсетіп келеді. Қос тараптың шабуыл әлеуеті мен қорғаныстағы теңгерімі бұл кездесудің 1:1 есебімен тең аяқталуына негіз болады.
    - **Valencia vs Osasuna (`ru`, 10,236 ms):** «Валенсия» показывает низкую результативность, забивая в среднем лишь 0.6 гола за последние 5 игр, тогда как «Осасуна» создает больше остроты со средним xG 1.48. При этом гости вынуждены обходиться без дисквалифицированного защитника Алехандро Катены, что ослабит их собственную оборону. С учетом этих показателей самым логичным и ожидаемым итогом встречи на «Месталье» выглядит ничья 1:1.
    - **Freiburg vs RB Leipzig (`kk`, 55,183 ms):** Фрайбург бұл маусымда өз алаңында өте жинақы ойнап, орташа есеппен 2.4 ұпай еншілеп келеді. Ал РБ Лейпциг соңғы кездесулерде орташа 3.4 гол және 3.11 xG көрсеткішімен шабуылда аса қауіпті. Қос команданың қазіргі бабы тең дәрежеде болғандықтан, тартысты ойын 1:1 есебімен аяқталуы ықтимал.
    - **Freiburg vs RB Leipzig (`ru`, 52,905 ms):** Фрайбург демонстрирует отличную домашнюю форму, набирая в среднем 2.4 очка за игру на Европа-Парк Штадион. В то же время РБ Лейпциг забивает в среднем 3.4 гола за матч в последних пяти турах и превосходит хозяев по Elo-рейтингу. Напряженный поединок претендентов на топ-4 должен завершиться боевой ничьей 1:1.

## 6. Prompt-Enrichment Regression Benchmarks (`#69` / `#68` / `#66` / `#72` / `#65` / `#67`)

### `[A21]` (#67) Compact Last-5 Attacker Lines (`l5_sum` + `l5`) & Starter Deduplication (`2026-11-30`)

- **Token & cost delta (exact `gemini-3.5-flash-lite:countTokens`):**
  - Anchor (`eng-premier-league:2026-27:everton:vs:liverpool`, `en`): `5,441` input tokens vs `4,889` on `#65` (**`+552` tokens**, `-65.6%` leaner than the `+1,604` verbose-dict estimate and below the `650–850` compact target via 5-int positional rows `[min,g,a,sh,sot]`, `attacker_l5_cols` emitted once, top-5 cap, and omitting redundant `position`/`form_rating` on starters already in `lineups`; `+1,664` cumulative vs pre-enrichment `3,777` baseline).
  - 30-match upcoming mean (`as_of=2026-11-29`): `5,454.8` (`en`, **`+558.0`** vs `#65`) / `5,887.8` single-call trilingual (min `5,672`, max `6,196`).
- **Live `eval_harness` verification (`as_of=2026-11-29`, 30 matches × `en`/`kk`/`ru` = 90 predictions, `gemini-3.5-flash-lite`, default single-call trilingual mode):**
  - **`33` API calls**, **87/90 (`96.7%`) first-try valid** (`en: 30/30`, `kk: 30/30`, `ru: 27/30`), `3` retries cleanly repaired on 1st retry, **`3 / 0` domain violations**, **`0` fallbacks (`0.0%`)**, **`PASS`** on `#67` selection rule (`>= 95%` first-try valid, `0` final violations, `0` fallbacks).
  - Latency **p50 `2,758 ms` / p95 `4,140 ms`**, mean tokens **`2,184 in / 258 out`** per prediction, est. **`$0.322 / 1,000`** predictions (`$0.966 / 1,000` matches — still **`-48.8%` cheaper** than the pre-`#72` 3-call baseline `$0.629 / 1k` preds despite all 5 prompt enrichments `#69`/`#68`/`#66`/`#65`/`#67`).

### `[A19]` (#65) Compact Last-10 `recent_matches` per Club (`2026-11-30`)

- **Token & cost delta (exact `gemini-3.5-flash-lite:countTokens`):**
  - Anchor (`eng-premier-league:2026-27:everton:vs:liverpool`, `en`): `4,889` input tokens vs `4,190` on `#66` (**`+699` tokens** vs `+1,096` verbose-dict estimate; compact 8-column positional rows `["date","opp","venue","gf","ga","xg_f","xg_a","rest_d"]` with `recent_matches_cols` emitted once at top level).
  - 30-match upcoming mean (`as_of=2026-11-29`): `4,896.8` (`en`, **`+699.4`** vs `#66`) / `5,329.8` single-call trilingual (min `5,119`, max `5,634`).
  - Marginal USD cost in default single-call trilingual mode: **`+$0.027 / 1,000` predictions** (`$0.280` vs `$0.253` on `#72`).
- **Live `eval_harness` verification (`as_of=2026-11-29`, 30 matches × `en`/`kk`/`ru` = 90 predictions, `gemini-3.5-flash-lite`, default single-call trilingual mode):**
  - **`31` API calls**, **88/90 (`97.8%`) first-try valid** (**`en: 29/30`**, **`kk: 30/30`**, **`ru: 29/30`**), `2` retries cleanly repaired on 1st retry, **`2 / 0` domain violations**, **`0` fallbacks (`0.0%`)**, **`PASS`** on all selection gates.
  - Latency **p50 `2,619 ms` / p95 `3,502 ms`**, mean tokens **`1,846 in / 238 out`** per prediction, est. **`$0.280 / 1,000`** predictions (`$0.840 / 1,000` matches).

### `[A25]` (#72) Single-Call Trilingual Generation (`en`/`kk`/`ru` in 1 Call vs 3 Calls) (`2026-11-30`)

- **Token & API-call delta (exact `gemini-3.5-flash-lite:countTokens`, Everton vs Liverpool anchor):**
  - 3-call per-language input tokens (`en` + `kk` + `ru`): `12,597` tokens (`3` HTTP calls/match).
  - 1-call trilingual input tokens: `4,440` tokens (`1` HTTP call/match) → **`-64.8%` input tokens** and **3× fewer API calls** (`396 → 132` per 18-day refresh; `144 → 48` per Top-5 matchweek).
- **Live side-by-side & adoption-gate benchmark (`as_of=2026-11-29`, 30 matches × `en`/`kk`/`ru` = 90 predictions, `gemini-3.5-flash-lite`):**
  - **3-call `per_lang` reference:** `95` API calls, `85/90` (`94.4%`, `en:28/30`, `kk:28/30`, `ru:29/30`) first-try valid, `5` retries, `5 / 1` domain violations, `1` fallback (`1.1%`), p50 `1,900 ms` / p95 `4,010 ms`, mean `4,459 in / 458 out` per prediction, est. **`$0.629 / 1,000` predictions** (`$1.887 / 1,000` matches).
  - **1-call `trilingual` (adopted default after prompt checklist refinement):** **`31` API calls** (`-67.4%` vs 3-call!), **89/90 (`98.9%`) first-try valid** — **`en: 30/30 (100.0%)`, `kk: 30/30 (100.0%)`, `ru: 29/30 (96.7%)`**, `1` retry cleanly repaired, **`1 / 0` domain violations**, **`0` fallbacks (`0.0%`)**, p50 `2,580 ms` / p95 `4,617 ms`, mean `1,603 in / 232 out` per prediction (`4,809 in / 696 out` per match), est. **`$0.253 / 1,000` predictions** (`$0.759 / 1,000` matches — **`-59.8%` USD cost**).
  - **Adoption decision:** **ADOPTED AS DEFAULT** (`LLM_SINGLE_CALL_TRILINGUAL=true`, overridable via `LLM_SINGLE_CALL_TRILINGUAL=false` or `--per-lang-calls`) — every individual locale (`en`, `kk`, `ru`) cleared the strict `>= 95%` first-try validity, `0` final violations, and `0` fallbacks gate while writing 100%-compatible per-language SQLite cache rows.

### `[A20]` (#66) Club 15-Minute Goal-Timing Profile (Last 10 + Season) & Gated Flags (`2026-11-30`)

- **Token & cost delta (exact `gemini-3.5-flash-lite:countTokens`, `en`):**
  - Anchor (`eng-premier-league:2026-27:everton:vs:liverpool`): `4,190` input tokens vs `3,937` on `#68` (**`+253` tokens** = `+$0.025 / 1,000` predictions on Flash-Lite; leaner than the `+272`-token estimate in `#66`). Everton emits `['second_half_heavy']` (`10/12` goals in 2nd half); Liverpool emits `['fast_starter_1_15']` (`4/18` goals in `1–15'`).
  - 30-match upcoming mean (`as_of=2026-11-29`, `en`): `4,197.4` input tokens (min `3,981`, max `4,514`; **`+254.9`** tokens vs `#68`). Across 60 club slots, `38/60` clubs emitted `54` sample-gated flags (`n >= 8` goals, `>= 1.5×` league prior / `>= 72%` half share) and `22/60` emitted `[]`.
- **Live `eval_harness` verification (`as_of=2026-11-29`, 30 matches × `en`/`kk`/`ru` = 90 predictions, `gemini-3.1-flash-lite`):**
  - **88/90 (`97.8%`) first-try valid** (`30/30` `en`, `30/30` `kk`, `28/30` `ru`), `2` retries (both cleanly repaired on 1st retry), **`2 / 0` domain violations**, **`0` fallbacks (`0.0%`)**, **`PASS`** on strict selection rule (`>= 95%` first-try, `0` final violations, `0` fallbacks).
  - Latency **p50 `2,385 ms` / p95 `28,552 ms`**, mean tokens **`4,314 in / 477 out`**, est. **`$0.622 / 1,000`** predictions. Narratives directly ground on timing flags (e.g., Auxerre's `second_half_vulnerable` cited in both `en` and `ru` while preserving honest `"illustrative scenario"` framing).

### `[A22]` (#68) Coach Tenure, Managerial-Change Flag, & Coach Sync Hygiene (`2026-11-30`)

- **Token & cost delta (exact `gemini-3.5-flash-lite:countTokens`, `en`):**
  - Anchor (`eng-premier-league:2026-27:everton:vs:liverpool`): `3,937` input tokens vs `3,833` on `#69` (**`+104` tokens** = `+$0.010 / 1,000` predictions on Flash-Lite; matches `#68` budget estimate exactly).
  - 30-match upcoming mean (`as_of=2026-11-29`, `en`): `3,942.5` input tokens (min `3,712`, max `4,254`; **`+102.9`** tokens vs `#69`).
- **Live `eval_harness` verification (`as_of=2026-11-29`, 30 matches × `en`/`kk`/`ru` = 90 predictions, `gemini-3.1-flash-lite`):**
  - **89/90 (`98.9%`) first-try valid** (`89/89 = 100.0%` of API responses; `0` retries, **`0 / 0` domain violations**, `1` transient upstream HTTP 503 fallback), latency **p50 `2,393 ms` / p95 `21,885 ms`**, mean tokens **`3,953 in / 466 out`**, est. **`$0.582 / 1,000`** predictions.

### `[A23]` (#69) Previous-Season Fallback, MW1 Empty-Scorer Guard, & 5-Year H2H Window (`2026-11-30`)

- **Token & cost delta (exact `gemini-3.5-flash-lite:countTokens`, `en`):**
  - Mid-season anchor (`eng-premier-league:2026-27:everton:vs:liverpool`, both clubs `played >= 10`): `3,833` input tokens vs `3,777` in `docs/llm-inputs.md` (`+56` tokens = `+$0.006 / 1,000` preds from the empty-squad guard + `last_meeting_season`; **`+0` tokens** from `prior_season_summary`, omitted when `played >= 10`).
  - 30-match upcoming mean (`as_of=2026-11-29`, `en`): `3,839.6` input tokens (min `3,610`, max `4,150`).
  - Early-season MW1 fixture (`eng-premier-league:2026-27:arsenal:vs:coventry-city`, `as_of=2026-08-21`, `played = 0`): `1,637` total input tokens (`+139` tokens = `+$0.014 / 1,000` preds for tier-tagged `prior_season_summary` on both clubs; zero crash, `predicted_scorers = []`).
- **Live `eval_harness` verification (`as_of=2026-11-29`, 30 matches × `en`/`kk`/`ru` = 90 predictions):**
  - `gemini-3.5-flash-lite` (default): **12/12 (`100.0%`)** live executed calls passed first-try (`0` retries, `0` domain violations, p50 `1,901 ms`, p95 `2,674 ms`, mean `3,750 in / 432 out`, est. `$0.548 / 1k`) before hitting Free Tier's `500 RPD` project cap (`HTTP 429 QuotaFailure` on call #13).
  - `gemini-3.1-flash-lite` (full 30-match × 3-locale = 90-call run, separate 500 RPD bucket): **88/90 (`97.8%`)** first-try valid (60/60 = `100.0%` in `kk` and `ru`, 28/30 in `en`; p50 `2,368 ms`, mean `3,946 in / 469 out`, est. `$0.582 / 1k`). The only 2 failures were English false positives on the humble negated phrase `"speculative rather than certain"`, fixed in `etl/src/touchline/llm/schemas.py` (`_NEGATED_CERTAINTY_EN_RE`) so negated humility passes cleanly while genuine certainty language remains strictly rejected.

## 7. Overriding the Model or Switching Providers

- Override the model at any time via `LLM_MODEL=<model-id>` in `.env` or GitHub repository variables (`vars.LLM_MODEL`).
- Switch providers via `LLM_PROVIDER`:
  - **Gemini (default):** `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite` (or `gemini-3.8-flash` on paid tier), `LLM_API_KEY=<gemini-key>`.
  - **OpenAI:** `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-4o-mini` (or `gpt-4.1-mini`), `LLM_API_KEY=<openai-key>`.
  - **Anthropic:** `LLM_PROVIDER=anthropic`, `LLM_MODEL=claude-haiku-4-5` (or `claude-sonnet-4-5`), `LLM_API_KEY=<anthropic-key>`.
  - **OpenAI-compatible:** `LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL=<endpoint>`, `LLM_MODEL=<model-id>`, `LLM_API_KEY=<key>`.
- Re-run this benchmark anytime with:
  ```bash
  PYTHONPATH=etl/src .venv/bin/python -m touchline.llm.eval_harness --as-of 2026-11-29 --sample-size 30 --delay-s 2.2 --output docs/llm-model-eval.md
  ```
