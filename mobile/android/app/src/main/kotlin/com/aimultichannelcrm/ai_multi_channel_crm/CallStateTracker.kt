package com.aimultichannelcrm.ai_multi_channel_crm

import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.telephony.PhoneStateListener
import android.telephony.TelephonyCallback
import android.telephony.TelephonyManager
import java.util.concurrent.Executor

internal class CallStateTransitionReducer {
    private var observedNonIdle = false
    private var lastDeviceState: Int? = null
    private var ended = false
    private var attributionLost = false

    fun accept(
        sessionId: String,
        deviceState: Int,
        timestampMs: Long,
    ): Map<String, Any?>? {
        if (ended || attributionLost || deviceState == lastDeviceState) return null
        if (deviceState == TelephonyManager.CALL_STATE_IDLE) {
            if (!observedNonIdle) return null
            ended = true
            lastDeviceState = deviceState
            return event(
                sessionId = sessionId,
                status = "ended",
                deviceState = "idle",
                timestampMs = timestampMs,
                note = "Telephony returned to idle after call activity; call direction is unverified.",
            )
        }

        observedNonIdle = true
        lastDeviceState = deviceState
        return when (deviceState) {
            TelephonyManager.CALL_STATE_RINGING -> {
                attributionLost = true
                event(
                    sessionId = sessionId,
                    status = "ringing",
                    deviceState = "ringing",
                    timestampMs = timestampMs,
                    note = "An incoming or unrelated call interrupted this session; it cannot be attributed to the lead call.",
                    attribution = "incoming_or_unrelated",
                )
            }

            TelephonyManager.CALL_STATE_OFFHOOK -> event(
                sessionId = sessionId,
                status = "active",
                deviceState = "offhook",
                timestampMs = timestampMs,
                note = "Device-level off-hook state; this does not prove the outgoing call was answered.",
            )

            else -> null
        }
    }

    private fun event(
        sessionId: String,
        status: String,
        deviceState: String,
        timestampMs: Long,
        note: String,
        attribution: String? = null,
    ): Map<String, Any?> = mapOf(
        "sessionId" to sessionId,
        "status" to status,
        "deviceState" to deviceState,
        "timestampMs" to timestampMs,
        "confirmed" to true,
        "source" to "telephony",
        "attribution" to attribution,
        "note" to note,
    )
}

internal class CallStateTracker(
    context: Context,
    private val emitEvent: (Map<String, Any?>) -> Unit,
) {
    private val appContext = context.applicationContext
    private val preferences = appContext.getSharedPreferences(
        PREFERENCES_NAME,
        Context.MODE_PRIVATE,
    )
    private val telephonyManager =
        appContext.getSystemService(Context.TELEPHONY_SERVICE) as? TelephonyManager
    private var activeSessionId: String? = null
    private var reducer: CallStateTransitionReducer? = null
    private var legacyListener: PhoneStateListener? = null
    private var telephonyCallback: TelephonyCallback? = null

    @Suppress("DEPRECATION")
    fun start(sessionId: String): Map<String, Any?> {
        if (activeSessionId == sessionId) {
            return mapOf("trackingAvailable" to true)
        }
        stop()
        val manager = telephonyManager
            ?: return unavailable("This device does not expose telephony state.")
        activeSessionId = sessionId
        reducer = CallStateTransitionReducer()
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                val callback = object : TelephonyCallback(),
                    TelephonyCallback.CallStateListener {
                    override fun onCallStateChanged(state: Int) {
                        onDeviceCallState(state)
                    }
                }
                manager.registerTelephonyCallback(
                    Executor { command ->
                        Handler(Looper.getMainLooper()).post(command)
                    },
                    callback,
                )
                telephonyCallback = callback
            } else {
                val listener = object : PhoneStateListener() {
                    override fun onCallStateChanged(state: Int, phoneNumber: String?) {
                        onDeviceCallState(state)
                    }
                }
                manager.listen(listener, PhoneStateListener.LISTEN_CALL_STATE)
                legacyListener = listener
            }
            onDeviceCallState(manager.callState)
            mapOf("trackingAvailable" to true)
        } catch (_: SecurityException) {
            stop()
            unavailable("Android denied access to call-state callbacks.")
        } catch (_: UnsupportedOperationException) {
            stop()
            unavailable("This Android device does not support call-state callbacks.")
        }
    }

    fun snapshot(sessionId: String): Map<String, Any?> {
        val prefix = sessionPrefix(sessionId)
        val status = preferences.getString("${prefix}status", null)
        val event = if (status == null) {
            null
        } else {
            mapOf(
                "sessionId" to sessionId,
                "status" to status,
                "deviceState" to preferences.getString("${prefix}deviceState", "unknown"),
                "timestampMs" to preferences.getLong("${prefix}timestampMs", 0L),
                "confirmed" to preferences.getBoolean("${prefix}confirmed", false),
                "source" to "telephony",
                "note" to preferences.getString("${prefix}note", null),
            )
        }
        return mapOf(
            "event" to event,
            "trackingAvailable" to (activeSessionId == sessionId),
        )
    }

    @Suppress("DEPRECATION")
    fun stop() {
        val manager = telephonyManager
        val callback = telephonyCallback
        if (manager != null && callback != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            manager.unregisterTelephonyCallback(callback)
        }
        val listener = legacyListener
        if (manager != null && listener != null) {
            manager.listen(listener, PhoneStateListener.LISTEN_NONE)
        }
        telephonyCallback = null
        legacyListener = null
        activeSessionId = null
        reducer = null
    }

    private fun onDeviceCallState(deviceState: Int) {
        val sessionId = activeSessionId ?: return
        val event = reducer?.accept(
            sessionId = sessionId,
            deviceState = deviceState,
            timestampMs = System.currentTimeMillis(),
        ) ?: return
        persist(event)
        emitEvent(event)
        if (event["status"] == "ended") stop()
    }

    private fun persist(event: Map<String, Any?>) {
        val sessionId = event["sessionId"] as String
        val prefix = sessionPrefix(sessionId)
        preferences.edit()
            .putString("${prefix}status", event["status"] as String)
            .putString("${prefix}deviceState", event["deviceState"] as String)
            .putLong("${prefix}timestampMs", event["timestampMs"] as Long)
            .putBoolean("${prefix}confirmed", event["confirmed"] as Boolean)
            .putString("${prefix}note", event["note"] as String)
            .apply()
    }

    private fun sessionPrefix(sessionId: String): String =
        "call_session_${sessionId}_"

    private fun unavailable(reason: String): Map<String, Any?> = mapOf(
        "trackingAvailable" to false,
        "trackingReason" to reason,
    )

    private companion object {
        const val PREFERENCES_NAME = "crm_call_state_tracking"
    }
}
