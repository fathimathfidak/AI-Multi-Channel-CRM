package com.aimultichannelcrm.ai_multi_channel_crm

import android.telephony.TelephonyManager
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CallStateTrackerTest {
    @Test
    fun initialIdleDoesNotEndAnUnobservedCall() {
        val reducer = CallStateTransitionReducer()

        assertNull(
            reducer.accept(
                sessionId = "session-1",
                deviceState = TelephonyManager.CALL_STATE_IDLE,
                timestampMs = 100L,
            ),
        )
    }

    @Test
    fun offhookAndSubsequentIdleProduceConfirmedTransitions() {
        val reducer = CallStateTransitionReducer()
        val active = reducer.accept(
            sessionId = "session-1",
            deviceState = TelephonyManager.CALL_STATE_OFFHOOK,
            timestampMs = 100L,
        )
        val ended = reducer.accept(
            sessionId = "session-1",
            deviceState = TelephonyManager.CALL_STATE_IDLE,
            timestampMs = 200L,
        )

        assertEquals("active", active?.get("status"))
        assertEquals("ended", ended?.get("status"))
        assertEquals(true, ended?.get("confirmed"))
        assertEquals(200L, ended?.get("timestampMs"))
    }

    @Test
    fun incomingRingingIsUnattributedAndCannotEndTheLeadSession() {
        val reducer = CallStateTransitionReducer()
        val ringing = reducer.accept(
            sessionId = "session-1",
            deviceState = TelephonyManager.CALL_STATE_RINGING,
            timestampMs = 100L,
        )

        assertEquals("ringing", ringing?.get("status"))
        assertEquals("incoming_or_unrelated", ringing?.get("attribution"))
        assertNull(
            reducer.accept(
                "session-1",
                TelephonyManager.CALL_STATE_OFFHOOK,
                200L,
            ),
        )
        assertNull(
            reducer.accept(
                "session-1",
                TelephonyManager.CALL_STATE_IDLE,
                300L,
            ),
        )
    }

    @Test
    fun repeatedStateAndEventsAfterEndAreIgnored() {
        val reducer = CallStateTransitionReducer()
        reducer.accept("session-1", TelephonyManager.CALL_STATE_OFFHOOK, 100L)

        assertNull(
            reducer.accept(
                "session-1",
                TelephonyManager.CALL_STATE_OFFHOOK,
                200L,
            ),
        )
        assertTrue(
            reducer.accept("session-1", TelephonyManager.CALL_STATE_IDLE, 300L)
                ?.containsKey("status") == true,
        )
        assertNull(
            reducer.accept(
                "session-1",
                TelephonyManager.CALL_STATE_OFFHOOK,
                400L,
            ),
        )
    }
}
