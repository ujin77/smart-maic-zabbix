# smart-maic-zabbix

Шаблони Zabbix для лічильників електроенергії **smart-MAIC** (D103 та сумісні), які
публікують телеметрію в MQTT. Дані збирає **Zabbix agent 2** через вбудований
MQTT-плагін (`mqtt.get`).

Є два шаблони, тобто два режими роботи:

| Шаблон | Як з'являються елементи | Zabbix 7.0 | Zabbix 8.0 |
|--------|------------------------|-----------|-----------|
| `smart-MAIC D103 by MQTT` | статичний набір для D103 (3 фази, температура, енергія за день і місяць, графіки, дашборд) | [файл](templates/7.0/template_smart_maic_mqtt.yaml) | [файл](templates/8.0/template_smart_maic_mqtt.yaml) |
| `smart-MAIC by MQTT Home Assistant discovery` | автоматично з discovery-конфігу Home Assistant, тому підходить і для інших моделей | [файл](templates/7.0/template_smart_maic_mqtt_ha.yaml) | [файл](templates/8.0/template_smart_maic_mqtt_ha.yaml) |

На один хост прив'язуйте **лише один** із них: у них однакові ключі MQTT-елементів.

Усі файли перевірено імпортом у Zabbix 7.0.32 і 8.0.0 та наскрізним тестом
(mosquitto з авторизацією → agent 2 → server). Версія 8.0 додатково готова до
Host Wizard (`wizard_ready`, підписи й секції макросів).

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

1. **Імпорт шаблону**: *Data collection → Templates → Import*, вибрати файл для своєї
   версії Zabbix. Шаблон з'явиться в групі `Templates/Power` під назвою
   `smart-MAIC D103 by MQTT`.
2. **Zabbix agent 2**, який має доступ до брокера. MQTT-плагін вбудований, окремо
   ставити не треба. Плагін працює **лише в активних перевірках**, тому в конфігурації
   агента потрібні `ServerActive` та `Hostname`. Агент може стояти будь-де, наприклад
   на самому Zabbix server чи proxy. Один агент може обслуговувати кілька лічильників:
   `Hostname` приймає список через кому.
   ```ini
   ServerActive=zabbix.example.lan
   Hostname=smartmaic-1828719796
   ```
3. **Хост у Zabbix** з ім'ям, яке збігається з `Hostname` агента (інтерфейс не
   потрібен), прив'язати шаблон і задати макроси:
   - `{$SMARTMAIC.SN}` — серійний номер пристрою, наприклад `1828719796`;
   - `{$SMARTMAIC.MQTT.URL}` — брокер з погляду агента: `tcp://mqtt.lan:1883`,
     `tls://mqtt.lan:8883` або `ws://...`;
   - `{$SMARTMAIC.MQTT.USER}` / `{$SMARTMAIC.MQTT.PASSWORD}`, якщо брокер вимагає
     авторизацію (пароль у шаблоні має тип *Secret text*).

   Для TLS з власним CA сертифікати задаються в конфігурації плагіна агента
   (`Plugins.MQTT.Default.TLSCAFile` тощо), див.
   [документацію MQTT-плагіна](https://www.zabbix.com/documentation/7.0/en/manual/appendix/config/zabbix_agent2_plugins/mqtt_plugin).

## Що збирається

| Елемент | Ключ | Одиниці |
|---------|------|---------|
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

Також є 5 графіків (напруга, струм, потужність, коефіцієнт потужності, лічильники
енергії) і дашборд шаблону **smart-MAIC overview**.

## Тригери

| Тригер | Важливість | Умова |
|--------|-----------|-------|
| Device is offline | High | у топіку availability `offline` |
| No telemetry for `{$SMARTMAIC.NODATA.TIMEOUT}` | Average | немає повідомлень у `.../JSON` (залежить від *offline*) |
| Phase N: Voltage is lost | High | напруга < `{$SMARTMAIC.VOLTAGE.LOSS}` |
| Phase N: Low voltage | Warning | весь `{$SMARTMAIC.VOLTAGE.PERIOD}` нижче `{$SMARTMAIC.VOLTAGE.MIN}` (залежить від *lost*) |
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
| `{$SMARTMAIC.NODATA.TIMEOUT}` | `5m` | час без телеметрії |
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
  | Other sensors discovery | решта сенсорів (енергія, PF, ...) | немає |
  | Switches discovery | `switch` | зміна стану (підписка на `stat_t` перемикача) |

- Контекст порогових макросів тут дорівнює **ідентифікатору компонента** з конфігу:
  `{$SMARTMAIC.VOLTAGE.MIN:"V2"}`, `{$SMARTMAIC.CURRENT.MAX:"AT"}`,
  `{$SMARTMAIC.POWER.MAX:"WT"}`. Для загального струму `AT` у шаблоні вже задано
  `{$SMARTMAIC.CURRENT.MAX:"AT"} = 96`.
- Метадані пристрою (назва, модель, серійний номер, залізо) та тригери *offline* і
  *no telemetry* такі самі, як у статичному шаблоні.
- Графіків і дашборду в цьому шаблоні немає: набір елементів заздалегідь невідомий.

Конфіг retained, тому агент отримує його одразу після підписки, а виявлення
повторюється, коли конфіг змінюється, і щонайменше раз на добу.

## Розробка

Обидва YAML-файли генеруються з одного джерела, тому вручну їх краще не правити:

```bash
pip install pyyaml
python3 tools/generate.py          # перезаписує templates/*/*.yaml
```

UUID детерміновані: повторна генерація їх не змінює, і повторний імпорт оновлює
наявні об'єкти, а не дублює їх.

Імпорт через API для перевірки:

```bash
ZBX_USER=Admin ZBX_PASSWORD=zabbix \
  python3 tools/zbx_import.py http://zabbix.lan templates/7.0/template_smart_maic_mqtt.yaml
# or with an API token: ZBX_TOKEN=... python3 tools/zbx_import.py ...
```
