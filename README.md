# smart-maic-zabbix

Шаблони Zabbix для лічильників електроенергії **smart-MAIC** (D103 та сумісні), які
публікують телеметрію в MQTT. Дані збирає **Zabbix agent 2** через вбудований
MQTT-плагін (`mqtt.get`).

Підтримується **Zabbix 8.0 і новіші**. Є два шаблони, тобто два режими роботи:

| Шаблон | Як з'являються елементи | Файл |
|--------|------------------------|------|
| `smart-MAIC D103 by MQTT` | статичний набір для D103 (3 фази, температура, енергія за день і місяць, графіки, дашборд) | [template_smart_maic_mqtt.yaml](templates/8.0/template_smart_maic_mqtt.yaml) |
| `smart-MAIC by MQTT Home Assistant discovery` | автоматично з discovery-конфігу Home Assistant, тому підходить і для інших моделей | [template_smart_maic_mqtt_ha.yaml](templates/8.0/template_smart_maic_mqtt_ha.yaml) |

На один хост прив'язуйте **лише один** із них: у них однакові ключі MQTT-елементів.

Шаблони перевірено імпортом у Zabbix 8.0.0 та наскрізним тестом (mosquitto з
авторизацією → agent 2 → server). Вони готові до Host Wizard (`wizard_ready`,
підписи й секції макросів).

## Як це працює

Пристрій публікує в топіки (префікс і серійний номер задаються макросами):

| Топік | Вміст | Що збирається |
|-------|-------|---------------|
| `smart-maic/<sn>/JSON` | `{"V1":..,"A1":..,"W1":..,"Wh1":..,"PF1":..,...}` | майстер-елемент, з нього залежні елементи через JSONPath |
| `smart-maic/<sn>/availability` | `online` / `offline` | доступність пристрою |
| `smart-maic/<sn>/OUT` | `1` / `0` | стан вбудованого реле |
| `homeassistant/device/smart-maic/<sn>/config` | Home Assistant discovery (retained) | назва, виробник, модель, серійний номер, версія заліза, список компонентів |

Agent 2 підписується на топіки і передає кожне повідомлення на сервер, тому інтервал
оновлення для MQTT-елементів не використовується (Zabbix сам виставляє `0`).

## Встановлення

1. **Імпорт шаблону**: *Data collection → Templates → Import*, вибрати файл потрібного
   режиму. Шаблон з'явиться в групі `Templates/Power`.
2. **Zabbix agent 2**, який має доступ до брокера. MQTT-плагін вбудований, окремо
   ставити не треба. Плагін працює **лише в активних перевірках**, тому в конфігурації
   агента потрібні `ServerActive` та `Hostname`. Агент може стояти будь-де, наприклад
   на самому Zabbix server чи proxy. Один агент може обслуговувати кілька лічильників:
   `Hostname` приймає список через кому.
   ```ini
   ServerActive=zabbix.example.lan
   Hostname=smartmaic-meter1
   ```
3. **Хост у Zabbix** з ім'ям, яке збігається з `Hostname` агента (інтерфейс не
   потрібен), прив'язати шаблон і задати макроси:
   - `{$SMARTMAIC.SN}` — серійний номер пристрою, наприклад `1234567890`;
   - `{$SMARTMAIC.MQTT.URL}` — брокер з погляду агента: `tcp://mqtt.lan:1883`,
     `tls://mqtt.lan:8883` або `ws://...`;
   - `{$SMARTMAIC.MQTT.USER}` / `{$SMARTMAIC.MQTT.PASSWORD}`, якщо брокер вимагає
     авторизацію (пароль у шаблоні має тип *Secret text*).

   Для TLS з власним CA сертифікати задаються в конфігурації плагіна агента
   (`Plugins.MQTT.Default.TLSCAFile` тощо), див.
   [документацію MQTT-плагіна](https://www.zabbix.com/documentation/8.0/en/manual/appendix/config/zabbix_agent2_plugins/mqtt_plugin).

## Відсутність даних і живлення

Лічильник живиться від мережі, тому якщо від нього немає повідомлень, найімовірніше
зникло живлення взагалі.

- **Data available** (`smartmaic.data.available`) — 1, якщо за останні
  `{$SMARTMAIC.NODATA.TIMEOUT}` (2 хв) прийшло хоча б одне повідомлення в
  `.../JSON`, інакше 0. Перераховується кожні `{$SMARTMAIC.UPDATE.INTERVAL}` (30 с).
  З нього малюється графік **Data availability** (є в обох шаблонах і на дашборді).
- **Напруга, струм, потужність, PF і суми** стають 0, коли даних немає. Для цього
  значення з MQTT спочатку потрапляє в службовий елемент `... (raw)`
  (`smartmaic.raw.voltage[1]` тощо), а видимий елемент обчислюється кожні
  `{$SMARTMAIC.UPDATE.INTERVAL}` як «останнє raw-значення × Data available». Через
  це графіки цих елементів мають крок 30 с, а не кожне повідомлення.
- **Лічильники енергії (Wh) і температура не обнуляються**: лічильник, що впав до 0,
  зламав би енергію за день і за місяць.
- Тригер **No data from the meter (power outage?)** (High) спрацьовує, коли
  Data available = 0. Тригери напруги в цей час не спрацьовують, тож при відключенні
  приходить одна проблема, а не по одній на фазу.

## Що збирається

| Елемент | Ключ | Одиниці |
|---------|------|---------|
| Data available | `smartmaic.data.available` | 1/0, див. розділ вище |
| Phase N: Voltage | `smartmaic.voltage[N]` | V |
| Phase N: Current | `smartmaic.current[N]` | A |
| Phase N: Active power | `smartmaic.power[N]` | W |
| Phase N: Energy | `smartmaic.energy[N]` | Wh (лічильник наростаючим підсумком) |
| Phase N: Power factor | `smartmaic.pf[N]` | % (пристрій шле 0..1, множиться на 100) |
| Total: Current / Active power / Energy | `smartmaic.{current,power,energy}.total` | сума трьох каналів |
| Total: Energy today | `smartmaic.energy.today` | Wh з опівночі (часовий пояс Zabbix server) |
| Total: Energy this month | `smartmaic.energy.month` | Wh з 1-го числа, рахується з трендів, тому запрацює через годину після першого значення місяця |
| Device temperature | `smartmaic.temperature` | °C (ключ `Temp`) |
| Device availability | `mqtt.get[...availability...]` | online/offline |
| Device name / Manufacturer / Model / Serial number / Hardware version | `smartmaic.device.{name,manufacturer,model,serial,hw}` | з об'єкта `dev` discovery-конфігу |
| Discovered components | `smartmaic.device.components` | ключі `cmps` з discovery-конфігу |
| Output relay state | `mqtt.get[...OUT...]` | On/Off |

Wh показуються з SI-префіксами, тобто як kWh/MWh.

### Дані з Home Assistant discovery

Пристрій публікує retained-повідомлення `homeassistant/device/smart-maic/<sn>/config`.
Шаблон підписується на нього (префікс задає `{$SMARTMAIC.HA.PREFIX}`) і бере з
нього метадані пристрою. Ці елементи прив'язані до інвентаря хоста (Name, Vendor,
Model, Serial number A, Hardware), тож якщо ввімкнути на хості
*Inventory → Automatic*, інвентар заповниться сам. Оскільки повідомлення retained,
воно приходить одразу після підписки агента, а далі лише коли пристрій його
перепублікує.

Також є 6 графіків (напруга, струм, потужність, коефіцієнт потужності, лічильники
енергії, доступність даних) і дашборд шаблону **smart-MAIC overview**.

## Тригери

| Тригер | Важливість | Умова |
|--------|-----------|-------|
| Device is offline | High | у топіку availability `offline` |
| No data from the meter for `{$SMARTMAIC.NODATA.TIMEOUT}` (power outage?) | High | Data available = 0 (залежить від *offline*) |
| Phase N: Voltage is lost | High | напруга < `{$SMARTMAIC.VOLTAGE.LOSS}`, поки дані є |
| Phase N: Low voltage | Warning | весь `{$SMARTMAIC.VOLTAGE.PERIOD}` нижче `{$SMARTMAIC.VOLTAGE.MIN}`, поки дані є (залежить від *lost*) |
| Phase N: High voltage | Average | весь період вище `{$SMARTMAIC.VOLTAGE.MAX}` |
| Phase N: High current | Average | весь `{$SMARTMAIC.CURRENT.PERIOD}` вище `{$SMARTMAIC.CURRENT.MAX}` |
| Total power is too high | Warning | сумарна потужність вище `{$SMARTMAIC.POWER.MAX}` |
| Device temperature is too high | Average | 5 хвилин температура пристрою вище `{$SMARTMAIC.TEMP.MAX}` |
| Output relay state has changed | Info | реле перемкнулося (закривається вручну) |

## Макроси

| Макрос | За замовчуванням | Опис |
|--------|------------------|------|
| `{$SMARTMAIC.MQTT.URL}` | `tcp://localhost:1883` | URL брокера з погляду агента |
| `{$SMARTMAIC.MQTT.USER}` | | логін MQTT |
| `{$SMARTMAIC.MQTT.PASSWORD}` | | пароль MQTT (secret) |
| `{$SMARTMAIC.MQTT.TOPIC.PREFIX}` | `smart-maic` | префікс топіків |
| `{$SMARTMAIC.HA.PREFIX}` | `homeassistant` | префікс Home Assistant discovery |
| `{$SMARTMAIC.SN}` | | серійний номер (обов'язково) |
| `{$SMARTMAIC.NODATA.TIMEOUT}` | `2m` | час без телеметрії, після якого заміри стають 0 |
| `{$SMARTMAIC.UPDATE.INTERVAL}` | `30s` | як часто перераховуються заміри й Data available |
| `{$SMARTMAIC.VOLTAGE.MIN}` | `207` | нижня межа напруги, V (230 V −10%) |
| `{$SMARTMAIC.VOLTAGE.MAX}` | `253` | верхня межа напруги, V (230 V +10%) |
| `{$SMARTMAIC.VOLTAGE.LOSS}` | `50` | нижче цього фаза вважається відсутньою, V |
| `{$SMARTMAIC.VOLTAGE.PERIOD}` | `2m` | період оцінки напруги |
| `{$SMARTMAIC.CURRENT.MAX}` | `32` | межа струму фази, A |
| `{$SMARTMAIC.CURRENT.PERIOD}` | `5m` | період оцінки струму та потужності |
| `{$SMARTMAIC.POWER.MAX}` | `15000` | межа сумарної потужності, W |
| `{$SMARTMAIC.TEMP.MAX}` | `60` | межа температури пристрою, °C |

Пороги напруги та струму підтримують **контекст з номером фази**, тож кожну фазу можна
налаштувати окремо. Наприклад, якщо третій канал не підключений:

```
{$SMARTMAIC.VOLTAGE.LOSS:"3"} = 0
{$SMARTMAIC.VOLTAGE.MIN:"3"}  = 0
```

## Режим Home Assistant discovery

Шаблон `smart-MAIC by MQTT Home Assistant discovery` читає retained-повідомлення
`homeassistant/device/smart-maic/<sn>/config` і створює елементи через LLD для
кожного компонента з `cmps`. Назви й одиниці беруться з конфігу (`name`,
`unit_of_meas`), а значення обчислюються за `val_tpl` з `smart-maic/<sn>/JSON`.

- Шаблони значень на кшталт `{{value_json.PF1*100}}` чи
  `{{value_json.A1+value_json.A2+value_json.A3}}` рахує JavaScript-препроцесинг
  Zabbix. Він розбирає лише арифметику (`+ - * /`, дужки, числа, ключі JSON) і нічого
  не виконує через `eval`. Компоненти з Jinja-логікою (`{% if ... %}`, наприклад `WD`)
  пропускаються, бо доступність і так відстежується окремо.
- Правила виявлення поділені за класом пристрою (`dev_cla`):

  | Правило | Компоненти | Тригери |
  |---------|-----------|---------|
  | Voltage sensors discovery | `voltage` | втрата фази, низька й висока напруга |
  | Current sensors discovery | `current` | великий струм |
  | Power sensors discovery | `power` | велика потужність |
  | Other measurements discovery | інші сенсори зі `stat_cla: measurement` (PF, ...) | немає |
  | Counters discovery | решта сенсорів (енергія, `total_increasing`) | немає, не обнуляються |
  | Switches discovery | `switch` | зміна стану (підписка на `stat_t` перемикача) |

- Контекст порогових макросів тут дорівнює **ідентифікатору компонента** з конфігу:
  `{$SMARTMAIC.VOLTAGE.MIN:"V2"}`, `{$SMARTMAIC.CURRENT.MAX:"AT"}`,
  `{$SMARTMAIC.POWER.MAX:"WT"}`. Для загального струму `AT` у шаблоні вже задано
  `{$SMARTMAIC.CURRENT.MAX:"AT"} = 96`.
- Вимірювання (усе, крім лічильників) так само обнуляються без даних: для кожного
  створюється пара `smartmaic.ha.raw.<тип>[<id>]` і `smartmaic.ha.<тип>[<id>]`.
- Метадані пристрою (назва, модель, серійний номер, залізо), Data available з
  графіком і тригери *offline* та *no data* такі самі, як у статичному шаблоні.
- Дашборд **smart-MAIC overview** має SVG-графіки, які самі підхоплюють виявлені
  елементи за тегом `component` (voltage, power, current, sensor, counter), і графік
  доступності даних.

Конфіг retained, тому агент отримує його одразу після підписки, а виявлення
повторюється, коли конфіг змінюється, і щонайменше раз на добу.

## Розробка

Усі YAML-файли генеруються з одного джерела, тому вручну їх краще не правити:

```bash
pip install pyyaml
python3 tools/generate.py          # перезаписує templates/*/*.yaml
```

UUID детерміновані: повторна генерація їх не змінює, і повторний імпорт оновлює
наявні об'єкти, а не дублює їх.

Імпорт через API для перевірки:

```bash
ZBX_USER=Admin ZBX_PASSWORD=zabbix \
  python3 tools/zbx_import.py http://zabbix.lan templates/8.0/template_smart_maic_mqtt.yaml
# or with an API token: ZBX_TOKEN=... python3 tools/zbx_import.py ...
```
