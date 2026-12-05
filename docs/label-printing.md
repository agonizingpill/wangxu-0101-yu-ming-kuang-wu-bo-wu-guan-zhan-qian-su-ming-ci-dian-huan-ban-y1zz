# 展签俗名排印

馆员为同厅各柜挑一件在展标本，系统按现行词典为每个柜拟一个核准俗名。同厅展签不重名；没合用的词就留空。

## 拟签

`plan-hall-labels`（operator）接收 `hall` 和 `picks`（每柜一项：`cabinet`、`accession`、`region`）。`region` 是牌上标的来处。系统对每件标本：

- 标本必须正在该柜展出，否则该柜留空（`specimen_not_on_display`）。
- 该柜已挂有效印签且矿物、来处一致时保留原签（`keep` / `already_printed`）；已挂待换或不符的签时留空（`label_pending_removal`），先揭下旧签。
- 否则在现行版中搜认可该矿、且覆盖「来处 + 本厅」的词；同一拼写在此语境下可能指向他矿的词不用（`ambiguous_in_context`）；已被厅内活签占用的词不用（`occupied_in_hall`）。
- 多个候选时优先更贴合本地叫法的词（地域、展厅更具体），让各地叫法都有机会上牌；同计划内先占先得的词记 `taken_in_plan`，落选记 `not_preferred`。
- 上次草签的词仍然合用就保留（`kept_previous_draft`），少重校几张草签。

每次拟签作为新一代（`plan_seq`）存档，`read-hall-plan`（admin/operator）给出整厅最新拟印叫法、每项取舍缘由、在挂活签及其状态。词典换版后旧计划的 `stale` 为真。

## 付印

`print-hall-labels`（operator）按 `batch_ref` 提交整厅当前计划：

- 计划的词典版必须仍是现行版（否则 `stale_edition`，需重新拟签）。
- 逐柜核对标本仍在该柜展出（否则 `stale_cabinet`，整批不印）。
- 同厅同词只占一次；两班同时提交时数据库唯一约束兜底，后到者得 `word_occupied`。
- 同一 `batch_ref` 同一载荷重试返回原回执，不重复占词；换载荷复用批号会被拒绝。

## 换版与揭下

签发新词典版时，仍挂在柜上、但新版已认不回原矿的印签自动标为 `pending_replace`（待换），回执里给出数量。待换签在揭下前仍占着词，同厅其他柜不能取用。`remove-label`（admin/operator）记录揭下并释放该词，之后重新拟签即可再付印。

```sh
python3 -m app call plan-hall-labels --role operator --body '{"hall":"NORTH-HALL","picks":[{"cabinet":"CAB-A12","accession":"JG-F01","region":"RIDGE"}]}'
python3 -m app call print-hall-labels --role operator --body '{"hall":"NORTH-HALL","batch_ref":"BATCH-N1"}'
python3 -m app call read-hall-plan --body '{"hall":"NORTH-HALL"}'
python3 -m app call remove-label --role operator --body '{"cabinet":"CAB-A12","note":"Worn tag taken down"}'
```
