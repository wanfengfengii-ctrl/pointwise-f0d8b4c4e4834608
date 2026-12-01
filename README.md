# 社区电子琴教室练习服务

教师发布练习谱，分配学员声部并开练。键盘上游逐次报告按键和松键。教师通过控台踩放踏板，查看实响和踏板原执，再将实奏与开练时的谱面对照。服务监听 IPv4 回环地址，使用 Python 3.11 标准库和 SQLite。开练固定谱版和分配，重复启动保留已有练习、操作及复盘。

```sh
python3 -B -m session.http --database classroom.sqlite3 --port 8080
python3 -B check_project.py
python3 -B demo.py
```

平台提供 `check_project.py`。在单独导出的源码目录中也可直接运行 `python3 -B -m unittest discover`。演示在临时数据库启动服务，经 HTTP 发布谱面、分声部开练、踩放踏板和封练，并重开原库领取复盘。

## JSON HTTP

POST 请求体为 UTF-8 JSON 对象，查询返回 JSON。用 `{id}` 表示练习号，用 `{version}` 表示谱版号。操作号是练习内的非空字符串，放入路径时按单一 URL 路径段编码。

| 方法和路径 | 输入与返回 |
| --- | --- |
| `POST /scores` | `parts` 含 `{name,min_pitch,max_pitch}`，`notes` 含 `{part,beat,pitch}`。成功为 201，包含 `score_version`、声部、原谱音和有序 `expectations`。 |
| `GET /scores/{version}` | 读取指定谱版。 |
| `POST /rehearsals` | 传 `score_version` 及 `assignments`，每项为 `{student,part}`。成功为 201，返回固定版、分配、预期和 `rehearsal_id`。 |
| `GET /rehearsals/{id}` | 读取当前练习状态及其固定上下文。 |
| `POST /rehearsals/{id}/keys` | `{action,part,pitch,beat}`，其中 `action` 为 `down` 或 `up`，松键加 `voice_id`。返回受理序位 `sequence`、任次 `voice_id` 和当时的 `voices`。 |
| `POST /rehearsals/{id}/operations` | `{operation_id,pedal,action}`，踏板为 `ordinary` 或 `selective`，动作是 `down` 或 `up`。返回 `accepted` 原执或 202 `pending`。 |
| `GET /rehearsals/{id}/operations/{operation_id}` | 查实或复领原操作。未到音源的原单仍为 202 `pending`。查询不会补投。 |
| `GET /rehearsals/{id}/voices` | 返回当前实响 `voices`，可带一个 `part` 查询参数。 |
| `POST /rehearsals/{id}/close` | 请求体 `{}`。签出或复领冻结复盘。 |
| `GET /rehearsals/{id}/review` | 按练习号读取冻结件。 |

举例，提交 `POST /scores`：

```json
{"parts":[{"name":"low","min_pitch":40,"max_pitch":55},{"name":"high","min_pitch":56,"max_pitch":72}],"notes":[{"part":"high","beat":4,"pitch":60},{"part":"low","beat":4,"pitch":48}]}
```

随后将返回的版号用于开练，可传 `{"score_version":1,"assignments":[{"student":"Lin","part":"low"},{"student":"Yu","part":"high"}]}`。学员分配随练习保存，每个学员可分配一个声部，同一声部可以分给多名学员。键盘消息使用声部。发声任次在练习内唯一，每次合法按键均有自己的任次，相同音高可以同时出现在多个发声记录中。松键的声部和音高必须与原任次相符，松键拍独立填写。音区两端可用，拍和音高接受整数，拍的数值不改变已经受理的现场顺序。

普通踏板踩下时给仍按键的任次加普通延音，踩下期间的新起音同样获得普通延音。选择性踏板在每次从放开转为踩下时锁住当时仍按键的任次。已在相同位置时，新号的动作仍可正式受理，但没有新的踏板位置变化。已踩下的选择性踏板再次收到踩下动作时，名单仍是本周期的锁选名单。`locked_voice_ids` 用于选择性踩下，其余动作的名单为空。释放一种踏板只移除它自己的理由。最后一个理由消失的序位是实际终止序位。待核响应没有 `source_sequence` 或 `locked_voice_ids`，正式受理可以锁中零个任次。练习结练后原号仍可复领。

输入或字段无效返回 400。未知谱版、练习、声部或操作返回 404。无有效原任次、同号异参、已结新动作、现场未结束和复盘未签返回 409。错误内容含 `error` 和 `message`，现场未结束时可带 `details.blockers`。失败的关练不签件，教师可继续放键、踩放踏板或续办待核原单。

## 复盘口径

谱面预期按整数拍、声部声明顺序及原谱内顺序排列，实奏把最后一项换成实际起音序位。相同拍、声部、音高逐项配对，同组实奏优先消耗最早未用的同组预期。复盘保留全部起音，包括额外音。每条实奏包含起音、松键、最后终止动作和延音出处。延音出处既记录踏板开始的操作号及序位，也记录该理由实际加到该任次和移除的序位。演示中的低声部 48 漏弹，高声部 60 弹两次。高音第一任次由普通踏板的释放结束，第二任次由选择性踏板的释放结束。
