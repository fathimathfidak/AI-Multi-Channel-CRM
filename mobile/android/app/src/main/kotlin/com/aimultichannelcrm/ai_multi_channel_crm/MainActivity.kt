package com.aimultichannelcrm.ai_multi_channel_crm

import android.Manifest
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import java.io.FileInputStream
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException

class MainActivity : FlutterActivity() {
    companion object {
        private const val CHANNEL = "com.aimultichannelcrm/recording_access"
        private const val CALL_STATE_EVENTS_CHANNEL =
            "com.aimultichannelcrm/call_state_events"
        private const val FOLDER_PICKER_REQUEST_CODE = 0xCA11
        private const val CALL_STATE_PERMISSION_REQUEST_CODE = 0xCA12
        private const val DOWNLOAD_SAVE_REQUEST_CODE = 0xCA13
    }

    private var pendingFolderResult: MethodChannel.Result? = null
    private var pendingDownloadSaveResult: MethodChannel.Result? = null
    private var pendingDownloadTransferId: String? = null
    private var pendingCallStatePermissionResult: MethodChannel.Result? = null
    private var callStateEventSink: EventChannel.EventSink? = null
    private val scanExecutor: ExecutorService = Executors.newSingleThreadExecutor()
    private val recordingDetectionService by lazy {
        RecordingDetectionService(applicationContext)
    }
    private var callStateTracker: CallStateTracker? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        EventChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            CALL_STATE_EVENTS_CHANNEL,
        ).setStreamHandler(
            object : EventChannel.StreamHandler {
                override fun onListen(
                    arguments: Any?,
                    events: EventChannel.EventSink,
                ) {
                    callStateEventSink = events
                }

                override fun onCancel(arguments: Any?) {
                    callStateEventSink = null
                }
            },
        )
        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            CHANNEL,
        ).setMethodCallHandler { call, result ->
            when (call.method) {
                "getDeviceInfo" -> result.success(
                    mapOf(
                        "manufacturer" to Build.MANUFACTURER,
                        "model" to Build.MODEL,
                        "androidVersion" to Build.VERSION.RELEASE,
                        "apiLevel" to Build.VERSION.SDK_INT,
                    ),
                )

                "selectFolder" -> selectFolder(result)

                "checkFolderAccess" ->
                    runDetectionOperation(result) {
                        recordingDetectionService.checkFolderAccess(
                            call.argument<String>("uri"),
                        )
                    }

                "scanRecordings", "scanFolder", "refreshFolderScan" ->
                    scanFolder(call.argument<String>("uri"), result)

                "forgetFolder" ->
                    runDetectionOperation(result) {
                        recordingDetectionService.forgetFolder(
                            call.argument<String>("uri"),
                        )
                    }

                "prepareRecordingUpload" ->
                    runDetectionOperation(result) {
                        recordingDetectionService.prepareRecordingUpload(
                            treeUri = call.argument<String>("treeUri"),
                            documentUri = call.argument<String>("documentUri"),
                            fileId = call.argument<String>("fileId"),
                        )
                    }

                "createRecordingDownloadTarget" ->
                    runDetectionOperation(result) {
                        recordingDetectionService.createRecordingDownloadTarget()
                    }

                "saveRecordingDownload" -> saveRecordingDownload(call, result)

                "releaseRecordingTransfer" ->
                    runDetectionOperation(result) {
                        recordingDetectionService.releaseRecordingTransfer(
                            call.argument<String>("transferId"),
                        )
                    }

                "requestCallStatePermission" -> requestCallStatePermission(result)

                "launchLeadCall" -> launchLeadCall(call, result)

                "getCallStateSnapshot" -> {
                    val sessionId = call.argument<String>("sessionId")
                    if (sessionId.isNullOrBlank()) {
                        result.error(
                            "invalid_session",
                            "A call session ID is required.",
                            null,
                        )
                    } else {
                        result.success(tracker().snapshot(sessionId))
                    }
                }

                "resumeCallStateTracking" -> resumeCallStateTracking(call, result)

                else -> result.notImplemented()
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun selectFolder(result: MethodChannel.Result) {
        if (pendingFolderResult != null) {
            result.error("picker_busy", "The folder picker is already open.", null)
            return
        }

        pendingFolderResult = result
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).apply {
            addFlags(
                Intent.FLAG_GRANT_READ_URI_PERMISSION or
                    Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION,
            )
        }
        try {
            startActivityForResult(intent, FOLDER_PICKER_REQUEST_CODE)
        } catch (error: ActivityNotFoundException) {
            pendingFolderResult = null
            result.error(
                "picker_unavailable",
                "This device does not provide a folder picker.",
                error.message,
            )
        }
    }

    private fun scanFolder(uriString: String?, result: MethodChannel.Result) {
        if (uriString.isNullOrBlank()) {
            result.error("invalid_uri", "A folder URI is required.", null)
            return
        }
        runDetectionOperation(result) {
            recordingDetectionService.scanRecordings(uriString)
        }
    }

    @Suppress("DEPRECATION")
    private fun saveRecordingDownload(
        call: io.flutter.plugin.common.MethodCall,
        result: MethodChannel.Result,
    ) {
        if (pendingDownloadSaveResult != null) {
            result.error(
                "picker_busy",
                "A recording save dialog is already open.",
                null,
            )
            return
        }
        val transferId = call.argument<String>("transferId")
        val fileName = call.argument<String>("fileName")
            ?.replace(Regex("[\\\\/:*?\"<>|\\r\\n]"), "_")
            ?.take(180)
            ?.takeIf { it.isNotBlank() }
            ?: "call-recording"
        try {
            recordingDetectionService.recordingDownloadTarget(transferId)
            pendingDownloadSaveResult = result
            pendingDownloadTransferId = transferId
            val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                addCategory(Intent.CATEGORY_OPENABLE)
                type = "audio/*"
                putExtra(Intent.EXTRA_TITLE, fileName)
                addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
            }
            startActivityForResult(intent, DOWNLOAD_SAVE_REQUEST_CODE)
        } catch (error: ActivityNotFoundException) {
            clearPendingDownload()
            result.error(
                "save_picker_unavailable",
                "This device does not provide a file save dialog.",
                error.message,
            )
        } catch (error: Exception) {
            clearPendingDownload()
            result.error(
                "recording_save_failed",
                error.message ?: error.javaClass.simpleName,
                null,
            )
        }
    }

    private fun completeRecordingDownloadSave(resultCode: Int, data: Intent?) {
        val result = pendingDownloadSaveResult ?: return
        val transferId = pendingDownloadTransferId
        clearPendingDownload()
        val uri = data?.data
        if (resultCode != Activity.RESULT_OK || uri == null) {
            result.success(mapOf("saved" to false, "cancelled" to true))
            return
        }
        try {
            val source = recordingDetectionService.recordingDownloadTarget(transferId)
            scanExecutor.execute {
                try {
                    FileInputStream(source).use { input ->
                        val output = contentResolver.openOutputStream(uri, "w")
                            ?: throw java.io.IOException(
                                "Android could not open the selected save location.",
                            )
                        output.use { input.copyTo(it) }
                    }
                    runOnUiThread { result.success(mapOf("saved" to true)) }
                } catch (error: Exception) {
                    runOnUiThread {
                        result.error(
                            "recording_save_failed",
                            error.message ?: error.javaClass.simpleName,
                            null,
                        )
                    }
                }
            }
        } catch (error: Exception) {
            result.error(
                "recording_save_failed",
                error.message ?: error.javaClass.simpleName,
                null,
            )
        }
    }

    private fun clearPendingDownload() {
        pendingDownloadSaveResult = null
        pendingDownloadTransferId = null
    }

    private fun runDetectionOperation(
        result: MethodChannel.Result,
        operation: () -> Map<String, Any?>,
    ) {
        try {
            scanExecutor.execute {
                try {
                    val response = operation()
                    runOnUiThread { result.success(response) }
                } catch (error: Exception) {
                    runOnUiThread {
                        result.error(
                            "recording_access_failed",
                            error.message ?: error.javaClass.simpleName,
                            null,
                        )
                    }
                }
            }
        } catch (_: RejectedExecutionException) {
            result.error(
                "recording_access_unavailable",
                "The recording access service is shutting down.",
                null,
            )
        }
    }

    private fun requestCallStatePermission(result: MethodChannel.Result) {
        if (!packageManager.hasSystemFeature(PackageManager.FEATURE_TELEPHONY)) {
            result.success(
                mapOf(
                    "supported" to false,
                    "granted" to false,
                    "reason" to "This device does not report telephony support.",
                ),
            )
            return
        }
        if (
            checkSelfPermission(Manifest.permission.READ_PHONE_STATE) ==
            PackageManager.PERMISSION_GRANTED
        ) {
            result.success(
                mapOf("supported" to true, "granted" to true),
            )
            return
        }
        if (pendingCallStatePermissionResult != null) {
            result.error(
                "permission_request_busy",
                "A call-state permission request is already in progress.",
                null,
            )
            return
        }
        pendingCallStatePermissionResult = result
        try {
            requestPermissions(
                arrayOf(Manifest.permission.READ_PHONE_STATE),
                CALL_STATE_PERMISSION_REQUEST_CODE,
            )
        } catch (error: SecurityException) {
            pendingCallStatePermissionResult = null
            result.error(
                "permission_request_failed",
                error.message ?: "Android could not request call-state permission.",
                null,
            )
        }
    }

    private fun launchLeadCall(
        call: io.flutter.plugin.common.MethodCall,
        result: MethodChannel.Result,
    ) {
        val sessionId = call.argument<String>("sessionId")?.trim()
        val phoneNumber = call.argument<String>("phoneNumber")?.trim()
        if (sessionId.isNullOrEmpty() || phoneNumber.isNullOrEmpty()) {
            result.error(
                "invalid_call",
                "A call session ID and lead phone number are required.",
                null,
            )
            return
        }

        val permissionGranted =
            checkSelfPermission(Manifest.permission.READ_PHONE_STATE) ==
                PackageManager.PERMISSION_GRANTED
        val tracking = if (!packageManager.hasSystemFeature(PackageManager.FEATURE_TELEPHONY)) {
            mapOf(
                "trackingAvailable" to false,
                "trackingReason" to "This device does not report telephony support.",
            )
        } else if (permissionGranted) {
            tracker().start(sessionId)
        } else {
            mapOf(
                "trackingAvailable" to false,
                "trackingReason" to "Call-state permission was not granted.",
            )
        }
        val intent = Intent(
            Intent.ACTION_DIAL,
            Uri.fromParts("tel", phoneNumber, null),
        )
        try {
            startActivity(intent)
            result.success(
                mapOf(
                    "launched" to true,
                    "trackingAvailable" to (tracking["trackingAvailable"] == true),
                    "trackingReason" to tracking["trackingReason"],
                ),
            )
        } catch (error: ActivityNotFoundException) {
            callStateTracker?.stop()
            result.success(
                mapOf(
                    "launched" to false,
                    "trackingAvailable" to false,
                    "trackingReason" to
                        (error.message ?: "No dialer is available on this device."),
                ),
            )
        } catch (error: SecurityException) {
            callStateTracker?.stop()
            result.success(
                mapOf(
                    "launched" to false,
                    "trackingAvailable" to false,
                    "trackingReason" to
                        (error.message ?: "Android denied the dialer launch."),
                ),
            )
        }
    }

    private fun resumeCallStateTracking(
        call: io.flutter.plugin.common.MethodCall,
        result: MethodChannel.Result,
    ) {
        val sessionId = call.argument<String>("sessionId")?.trim()
        if (sessionId.isNullOrEmpty()) {
            result.error(
                "invalid_session",
                "A call session ID is required.",
                null,
            )
            return
        }
        if (
            checkSelfPermission(Manifest.permission.READ_PHONE_STATE) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            result.success(
                mapOf(
                    "trackingAvailable" to false,
                    "trackingReason" to "Call-state permission is unavailable.",
                ),
            )
            return
        }
        result.success(tracker().start(sessionId))
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != CALL_STATE_PERMISSION_REQUEST_CODE) return

        val result = pendingCallStatePermissionResult ?: return
        pendingCallStatePermissionResult = null
        val permissionIndex = permissions.indexOf(Manifest.permission.READ_PHONE_STATE)
        val granted = permissionIndex >= 0 &&
            grantResults.getOrNull(permissionIndex) == PackageManager.PERMISSION_GRANTED
        result.success(
            mapOf(
                "supported" to true,
                "granted" to granted,
                "reason" to if (granted) {
                    null
                } else {
                    "Call-state permission was denied. The dialer can still open, but tracking is unavailable."
                },
            ),
        )
    }

    @Suppress("DEPRECATION")
    override fun onActivityResult(
        requestCode: Int,
        resultCode: Int,
        data: Intent?,
    ) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == DOWNLOAD_SAVE_REQUEST_CODE) {
            completeRecordingDownloadSave(resultCode, data)
            return
        }
        if (requestCode != FOLDER_PICKER_REQUEST_CODE) return

        val result = pendingFolderResult ?: return
        pendingFolderResult = null

        val uri = data?.data
        if (resultCode != Activity.RESULT_OK || uri == null) {
            result.success(null)
            return
        }

        try {
            result.success(
                recordingDetectionService.persistFolderReadPermission(
                    uri.toString(),
                    data.flags,
                ),
            )
        } catch (error: Exception) {
            result.error(
                "folder_permission_failed",
                error.message ?: error.javaClass.simpleName,
                null,
            )
        }
    }

    override fun onDestroy() {
        callStateTracker?.stop()
        callStateEventSink = null
        pendingDownloadSaveResult?.error(
            "activity_destroyed",
            "The activity closed before the recording could be saved.",
            null,
        )
        clearPendingDownload()
        scanExecutor.shutdown()
        super.onDestroy()
    }

    private fun tracker(): CallStateTracker =
        callStateTracker ?: CallStateTracker(applicationContext) { event ->
            callStateEventSink?.success(event)
        }.also { callStateTracker = it }
}
