package com.vgm.glasses

import org.json.JSONArray
import org.json.JSONObject

/**
 * 단계 카드 한 장 (서버 StepView와 같다).
 * order가 null이면 주의사항. lines의 첫 줄이 지시, 다음 줄부터 이유와 결과.
 * say는 데모에서만: 이 단계를 안내하는 자연스러운 한두 문장.
 */
data class Card(val id: String, val order: Int?, val lines: List<String>, val say: String?, val imageUrl: String?) {
    /** 목록에 쓰는 머리말 (웹 head()와 같다). */
    val head: String get() = lines.firstOrNull() ?: if (order != null) "${order}단계" else "주의"
}

/**
 * 질문에 대한 응답 (서버 HudResponse). 웹이 받는 것과 같다.
 *   kind: procedure(단계별 안내) / answer(답) / next(데모: 다음 단계로) / none(못 찾음)
 *   lines: procedure는 작업 이름(데모는 안내 첫마디), answer는 답, none은 찾지 못했다는 말
 */
data class Reply(
    val kind: String,
    val question: String,
    val title: String?,
    val lines: List<String>,
    val imageUrl: String?,
    val stepId: String?,
    val clipId: String?,
    val cards: List<Card>,
) {
    companion object {
        fun from(json: JSONObject) = Reply(
            kind = json.getString("kind"),
            question = json.optString("question"),
            title = json.optStringOrNull("title"),
            lines = strings(json.optJSONArray("lines")),
            imageUrl = json.optStringOrNull("image_url"),
            stepId = json.optStringOrNull("step_id"),
            clipId = json.optStringOrNull("clip_id"),
            cards = json.optJSONArray("steps").let { a ->
                if (a == null) emptyList() else (0 until a.length()).map { i ->
                    val step = a.getJSONObject(i)
                    Card(
                        id = step.getString("id"),
                        order = if (step.isNull("order")) null else step.getInt("order"),
                        lines = strings(step.optJSONArray("lines")),
                        say = step.optStringOrNull("say"),
                        imageUrl = step.optStringOrNull("image_url"),
                    )
                }
            },
        )
    }
}

/**
 * 기억 만들기가 끝난 클립에서 "무엇을 기억했는지" (웹 장면 기록하기 카드의 목록과 같다).
 * GET /api/clips/{id} 의 memory(task, steps, cautions)와 scene(objects)에서 만든다.
 */
data class Remembered(val task: String, val stepCount: Int, val cautionCount: Int, val items: List<String>) {
    companion object {
        fun from(state: JSONObject): Remembered? {
            val memory = state.optJSONObject("memory") ?: return null
            val names = mutableMapOf<String, String>()
            state.optJSONObject("scene")?.optJSONArray("objects")?.let { a ->
                for (i in 0 until a.length()) a.getJSONObject(i).let { names[it.getString("id")] = it.optString("name") }
            }
            fun line(item: JSONObject): String {
                val refs = item.optJSONArray("references") ?: JSONArray()
                val target = (0 until refs.length()).map { refs.getJSONObject(it) }.firstNotNullOfOrNull { ref ->
                    names[ref.optString("object_id")]?.takeIf { it.isNotBlank() }
                        ?: ref.optStringOrNull("said")?.let { "“$it”" }
                }
                val head = if (item.isNull("order") || !item.has("order")) "주의:" else "${item.getInt("order")}."
                return "$head ${if (target != null) "$target → " else ""}${item.optString("instruction")}"
            }
            val steps = memory.optJSONArray("steps") ?: JSONArray()
            val cautions = memory.optJSONArray("cautions") ?: JSONArray()
            val items = (0 until steps.length()).map { line(steps.getJSONObject(it)) } +
                (0 until cautions.length()).map { line(cautions.getJSONObject(it)) }
            return Remembered(memory.optString("task"), steps.length(), cautions.length(), items)
        }
    }
}

private fun strings(array: JSONArray?): List<String> =
    if (array == null) emptyList() else (0 until array.length()).map { array.getString(it) }

fun JSONObject.optStringOrNull(key: String): String? = if (!has(key) || isNull(key)) null else getString(key)
