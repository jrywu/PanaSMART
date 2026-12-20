[![Marketplace](https://img.shields.io/badge/Marketplace-Custom-41BDF5.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jrywu&repository=PanaSMART&category=integration)
[![Version](https://img.shields.io/github/manifest-json/v/jrywu/PanaSMART?filename=custom_components%2Fpanasmart%2Fmanifest.json)](https://github.com/jrywu/PanaSMART)
[![Validate](https://github.com/jrywu/PanaSMART/actions/workflows/validate.yml/badge.svg)](https://github.com/jrywu/PanaSMART/actions/workflows/validate.yml)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.3%2B-18BCF2.svg?logo=home-assistant&logoColor=white)](https://www.home-assistant.io/)
[![pypanasmart](https://img.shields.io/pypi/v/pypanasmart?label=pypanasmart)](https://pypi.org/project/pypanasmart/)
[![License](https://img.shields.io/github/license/jrywu/PanaSMART)](../LICENSE.md)

[繁體中文](../README.md) | English

<img src="https://raw.githubusercontent.com/jrywu/PanaSMART/master/custom_components/panasmart/brand/icon@2x.png" alt="PanaSMART" width="96">

# PanaSMART

Home Assistant integration for the Panasonic Smart App (IoT TW). It controls appliances locally and falls back to the cloud only when the local connection fails.

Works with Taiwan models that use the CZ-T006 or CZ-T007 module or built-in Wi-Fi.

- Local control that responds within seconds
- Optional account. PanaSMART finds appliances by scanning the local network
- Every feature the module reports (ECONAVI, nanoeX, filter alert and more)
- Cumulative energy per appliance, ready for the Energy dashboard
- Traditional Chinese and English UI

This integration is based on the [pypanasmart](https://github.com/jrywu/pypanasmart) module, available on [PyPI](https://pypi.org/project/pypanasmart/).

# Installation

### Via Marketplace (recommended)

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jrywu&repository=PanaSMART&category=integration)

Search for `PanaSMART` in the Marketplace and install it.

### Manually

Copy `custom_components/panasmart` into your `custom_components/`.

# Configuration

1. Search for `PanaSMART` in the integration list
2. Enter your Smart App account, or tick "Set up on the LAN without an account"
3. Pick the appliances to add

# Appendix

### Supported appliances

| Appliance type | Entity types | Tested on |
| ----------- | ------------ | --------- |
| Air conditioner | climate, sensor, switch, select, number, button | CS-UJ22BA2, CS-UJ36BA2, CS-UJ71BA2 |
| Dehumidifier | humidifier, fan, sensor, binary_sensor, switch, select | F-Y24EX, F-YV34NNK |
| Air purifier | switch, select, sensor | not tested |
| ERV | switch, select, button, sensor | not tested |
| Clothes dryer | switch, select, sensor | not tested |
| Washing machine | sensor | not tested |
| Refrigerator | select, switch, sensor | not tested |

### Debugging

```yaml
logger:
  logs:
    custom_components.panasmart: debug
```
