[![Marketplace](https://img.shields.io/badge/Marketplace-Custom-41BDF5.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jrywu&repository=PanaSMART&category=integration)
[![版本](https://img.shields.io/github/manifest-json/v/jrywu/PanaSMART?filename=custom_components%2Fpanasmart%2Fmanifest.json&label=%E7%89%88%E6%9C%AC)](https://github.com/jrywu/PanaSMART)
[![驗證](https://github.com/jrywu/PanaSMART/actions/workflows/validate.yml/badge.svg)](https://github.com/jrywu/PanaSMART/actions/workflows/validate.yml)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.3%2B-18BCF2.svg?logo=home-assistant&logoColor=white)](https://www.home-assistant.io/)
[![pypanasmart](https://img.shields.io/pypi/v/pypanasmart?label=pypanasmart)](https://pypi.org/project/pypanasmart/)
[![授權](https://img.shields.io/github/license/jrywu/PanaSMART?label=%E6%8E%88%E6%AC%8A)](LICENSE.md)

[English](docs/README.en.md) | 繁體中文

<img src="https://raw.githubusercontent.com/jrywu/PanaSMART/master/custom_components/panasmart/brand/icon@2x.png" alt="PanaSMART" width="96">

# PanaSMART

Home Assistant 的 Panasonic Smart App（IoT TW）整合套件。

支援 CZ-T006、CZ-T007 外接模組與內建 Wi-Fi 的台灣機種。

特點如下：

- 本地控制家電，即時反應，本地連結失敗時才改走雲端
- 帳號選填，可掃描本地網路加入家電
- 支援模組回報的所有功能（ECONAVI、nanoeX、濾網提醒等）
- 每台家電的累計用電量，可用於能源儀表板
- 繁體中文與英文介面

本整合基於 [pypanasmart](https://github.com/jrywu/pypanasmart) 模組，可從 [PyPI](https://pypi.org/project/pypanasmart/) 安裝。

# 安裝方法

### 透過 Marketplace 安裝（建議）

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jrywu&repository=PanaSMART&category=integration)

在 Marketplace 中搜尋 `PanaSMART` 並安裝

### 手動安裝

複製 `custom_components/panasmart` 至你的 `custom_components/`

# 設定方法

1. 在「新增整合」的列表中搜尋 `PanaSMART`
2. 輸入 Smart App 帳號，或勾選「不使用帳號，只用本地控制」
3. 選擇要加入的家電

# 附錄

### 支援的家電

| 家電類型 | 實體類型 | 實測機型 |
| ------- | ------- | ------- |
| 冷氣 | climate、sensor、switch、select、number、button | CS-UJ22BA2、CS-UJ36BA2、CS-UJ71BA2 |
| 除濕機 | humidifier、fan、sensor、binary_sensor、switch、select | F-Y24EX、F-YV34NNK |
| 空氣清淨機 | switch、select、sensor | 未測試 |
| 全熱交換器 | switch、select、button、sensor | 未測試 |
| 乾衣機 | switch、select、sensor | 未測試 |
| 洗衣機 | sensor | 未測試 |
| 冰箱 | select、switch、sensor | 未測試 |

### 除錯

```yaml
logger:
  logs:
    custom_components.panasmart: debug
```
