package io.github.jingyonglee.jchess

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class Maia2InferenceEngineTest {
    @Test
    fun selectsLogitsMaiaAndLogitsValueIgnoringSideInfo() {
        val available = linkedSetOf("logits_maia", "logits_side_info", "logits_value")
        val selected = Maia2InferenceEngine.selectOutputNames(available)
        assertEquals(linkedSetOf("logits_maia", "logits_value"), selected)
    }

    @Test
    fun rejectsModelMissingLogitsMaia() {
        assertNull(Maia2InferenceEngine.selectOutputNames(setOf("logits_side_info", "logits_value")))
    }

    @Test
    fun extractsOnlySingleScalarValueAndRejectsSideInfoVector() {
        assertEquals(0.25f, Maia2InferenceEngine.extractScalarValue(floatArrayOf(0.25f))!!, 1e-6f)
        assertNull(Maia2InferenceEngine.extractScalarValue(FloatArray(2021) { 0.1f }))
        assertNull(Maia2InferenceEngine.extractScalarValue(FloatArray(0)))
        assertNull(Maia2InferenceEngine.extractScalarValue(null))
    }
}
