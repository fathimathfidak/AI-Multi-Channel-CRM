package com.aimultichannelcrm.ai_multi_channel_crm

import android.content.Context
import android.content.Intent
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.DocumentsContract.Document
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.util.UUID
import java.security.MessageDigest

internal data class RecordingDocument(
    val documentId: String?,
    val name: String?,
    val mimeType: String?,
    val sizeBytes: Long?,
    val lastModifiedMs: Long?,
)

internal interface RecordingFolderAccess {
    fun rootDocumentId(treeUri: String): String?
    fun folderName(treeUri: String, documentId: String): String?
    fun listChildren(treeUri: String, documentId: String): List<RecordingDocument>
    fun documentUri(treeUri: String, documentId: String): String
    fun hasPersistedReadPermission(treeUri: String): Boolean
    fun takePersistableReadPermission(treeUri: String)
    fun releasePersistedReadPermission(treeUri: String)
    fun isReadable(documentUri: String): Boolean
    fun durationMs(documentUri: String): Long?
    fun openDocument(documentUri: String): java.io.InputStream
}

internal interface RecordingScanHistory {
    fun read(treeUri: String): Set<String>?
    fun write(treeUri: String, fileIds: Set<String>)
    fun forget(treeUri: String)
}

internal object RecordingFileSupport {
    private val audioExtensions = setOf(
        "3gp", "aac", "amr", "awb", "caf", "flac", "m4a",
        "mp3", "oga", "ogg", "opus", "wav", "webm", "wma",
    )

    fun isAudioFile(name: String?, mimeType: String?): Boolean {
        if (mimeType?.startsWith("audio/", ignoreCase = true) == true) return true
        val extension = name
            ?.substringAfterLast('.', "")
            ?.lowercase()
            .orEmpty()
        return extension in audioExtensions
    }

    fun stableFileId(documentUri: String): String {
        val digest = MessageDigest.getInstance("SHA-256")
            .digest(documentUri.toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { byte ->
            "%02x".format(byte.toInt() and 0xff)
        }
    }
}

internal class RecordingDetectionService(
    private val folderAccess: RecordingFolderAccess,
    private val history: RecordingScanHistory,
    private val transferDirectory: File? = null,
) {
    constructor(context: Context) : this(
        SafRecordingFolderAccess(context),
        SharedPreferencesRecordingScanHistory(context),
        File(context.cacheDir, "recording_transfers"),
    )

    fun prepareRecordingUpload(
        treeUri: String?,
        documentUri: String?,
        fileId: String?,
    ): Map<String, Any?> {
        require(!documentUri.isNullOrBlank()) { "A recording document URI is required." }
        require(fileId?.matches(Regex("[a-f0-9]{64}")) == true) {
            "The recording identifier is invalid."
        }

        val access = inspectFolderAccess(treeUri)
        check(access.folderAccessible && access.persistedReadPermission) {
            "Recording folder access is unavailable or not persisted. Re-select the folder."
        }
        val scan = scanRecordings(treeUri)
        @Suppress("UNCHECKED_CAST")
        val files = scan["files"] as? List<Map<String, Any?>> ?: emptyList()
        val recording = files.firstOrNull {
            it["fileId"] == fileId && it["documentUri"] == documentUri
        } ?: throw IOException(
            "The recording is no longer available in the selected folder. Refresh recordings.",
        )
        check(recording["readable"] == true) {
            "Android cannot read this recording. Check folder access and try again."
        }

        val directory = requireTransferDirectory()
        cleanupOldTransfers(directory)
        val transferId = UUID.randomUUID().toString().replace("-", "")
        val target = File(directory, "$transferId.upload")
        var copiedBytes = 0L
        try {
            folderAccess.openDocument(documentUri).use { input ->
                FileOutputStream(target).use { output ->
                    val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
                    while (true) {
                        val read = input.read(buffer)
                        if (read < 0) break
                        copiedBytes += read
                        check(copiedBytes <= MAX_TRANSFER_BYTES) {
                            "The recording exceeds the supported local transfer size."
                        }
                        output.write(buffer, 0, read)
                    }
                    output.fd.sync()
                }
            }
            check(copiedBytes > 0) { "The recording file is empty." }
        } catch (error: Exception) {
            target.delete()
            throw error
        }
        return mapOf(
            "transferId" to transferId,
            "filePath" to target.absolutePath,
            "name" to recording["name"],
            "mimeType" to recording["mimeType"],
            "sizeBytes" to copiedBytes,
        )
    }

    fun createRecordingDownloadTarget(): Map<String, Any?> {
        val directory = requireTransferDirectory()
        cleanupOldTransfers(directory)
        val transferId = UUID.randomUUID().toString().replace("-", "")
        val target = File(directory, "$transferId.download")
        check(target.createNewFile()) { "A temporary recording file could not be created." }
        return mapOf(
            "transferId" to transferId,
            "filePath" to target.absolutePath,
        )
    }

    fun recordingDownloadTarget(transferId: String?): File {
        val id = transferId?.takeIf { it.matches(Regex("[a-f0-9]{32}")) }
            ?: throw IllegalArgumentException("The recording transfer ID is invalid.")
        val directory = requireTransferDirectory()
        return File(directory, "$id.download")
            .takeIf { it.isFile }
            ?: throw IOException("The temporary recording download is unavailable.")
    }

    fun releaseRecordingTransfer(transferId: String?): Map<String, Any?> {
        val id = transferId?.takeIf { it.matches(Regex("[a-f0-9]{32}")) }
            ?: throw IllegalArgumentException("The recording transfer ID is invalid.")
        val directory = requireTransferDirectory()
        val deleted = File(directory, "$id.upload").delete() or
            File(directory, "$id.download").delete()
        return mapOf("success" to true, "deleted" to deleted)
    }

    private fun requireTransferDirectory(): File {
        val directory = transferDirectory
            ?: throw IllegalStateException("Recording transfers are unavailable.")
        check(directory.exists() || directory.mkdirs()) {
            "The private recording transfer directory could not be created."
        }
        return directory
    }

    private fun cleanupOldTransfers(directory: File) {
        val cutoff = System.currentTimeMillis() - TRANSFER_RETENTION_MS
        directory.listFiles()
            ?.filter { it.isFile && it.lastModified() < cutoff }
            ?.forEach { it.delete() }
    }

    private companion object {
        const val MAX_TRANSFER_BYTES = 1024L * 1024L * 1024L
        const val TRANSFER_RETENTION_MS = 24L * 60L * 60L * 1000L
    }

    fun persistFolderReadPermission(
        treeUri: String,
        grantedFlags: Int,
    ): Map<String, Any?> {
        val rootDocumentId = folderAccess.rootDocumentId(treeUri)
        if (rootDocumentId == null) {
            return mapOf(
                "uri" to treeUri,
                "persistedReadPermission" to false,
                "permissionError" to "Android returned an invalid folder URI.",
            )
        }

        var permissionError: String? = null
        if (grantedFlags and Intent.FLAG_GRANT_READ_URI_PERMISSION == 0) {
            permissionError = "The folder provider did not grant read access."
        } else if (
            grantedFlags and Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION == 0
        ) {
            permissionError = "The folder provider did not grant persistable access."
        } else {
            try {
                folderAccess.takePersistableReadPermission(treeUri)
            } catch (error: SecurityException) {
                permissionError = error.message
                    ?: "Android denied persistent read access to this folder."
            } catch (error: IllegalArgumentException) {
                permissionError = error.message
                    ?: "Android rejected persistent access to this folder."
            }
        }

        val persisted = folderAccess.hasPersistedReadPermission(treeUri)
        if (permissionError == null && !persisted) {
            permissionError = "Persistent read access was not recorded by Android."
        }
        return mapOf(
            "uri" to treeUri,
            "persistedReadPermission" to persisted,
            "permissionError" to permissionError,
        )
    }

    fun checkFolderAccess(treeUri: String?): Map<String, Any?> {
        val check = inspectFolderAccess(treeUri)
        return check.toMap()
    }

    fun scanRecordings(treeUri: String?): Map<String, Any?> {
        val check = inspectFolderAccess(treeUri)
        if (!check.folderAccessible || treeUri == null || check.rootDocumentId == null) {
            return emptyScan(check)
        }

        val directories = ArrayDeque<String>()
        val visitedDirectories = mutableSetOf<String>()
        val recordings = linkedMapOf<String, RecordingMetadata>()
        val accessErrors = check.accessErrors.toMutableList()
        var rootAccessible = true
        directories.add(check.rootDocumentId)

        while (directories.isNotEmpty()) {
            val directoryId = directories.removeFirst()
            if (!visitedDirectories.add(directoryId)) continue
            try {
                for (entry in folderAccess.listChildren(treeUri, directoryId)) {
                    val documentId = entry.documentId
                    if (documentId.isNullOrBlank()) {
                        accessErrors.add(
                            "The folder provider returned an entry without a document ID.",
                        )
                        continue
                    }
                    if (entry.mimeType == DocumentsContract.Document.MIME_TYPE_DIR) {
                        directories.add(documentId)
                        continue
                    }
                    if (!RecordingFileSupport.isAudioFile(entry.name, entry.mimeType)) {
                        continue
                    }

                    try {
                        val uri = folderAccess.documentUri(treeUri, documentId)
                        val stableId = RecordingFileSupport.stableFileId(uri)
                        if (recordings.containsKey(stableId)) continue
                        recordings[stableId] = inspectRecording(
                            stableId = stableId,
                            documentUri = uri,
                            entry = entry,
                        )
                    } catch (error: Exception) {
                        accessErrors.add(
                            "An audio file could not be inspected: " +
                                (entry.name ?: documentId) +
                                " (" +
                                (error.message ?: error.javaClass.simpleName) +
                                ")",
                        )
                    }
                }
            } catch (error: SecurityException) {
                accessErrors.add(
                    "Access to a selected folder entry was denied: " +
                        (error.message ?: "permission error"),
                )
                if (directoryId == check.rootDocumentId) rootAccessible = false
            } catch (error: Exception) {
                accessErrors.add(
                    "A selected folder entry could not be listed: " +
                        (error.message ?: error.javaClass.simpleName),
                )
                if (directoryId == check.rootDocumentId) rootAccessible = false
            }
        }

        if (!rootAccessible) {
            return emptyScan(
                check.copy(
                    folderAccessible = false,
                    accessErrors = accessErrors,
                ),
            )
        }

        val previousIds = history.read(treeUri)
        val currentIds = recordings.keys
        val newIds = if (previousIds == null) {
            emptySet()
        } else {
            currentIds - previousIds
        }
        for ((id, recording) in recordings.toMap()) {
            recordings[id] = recording.copy(isNew = id in newIds)
        }

        var historyError: String? = null
        try {
            history.write(treeUri, (previousIds.orEmpty() + currentIds).toSet())
        } catch (error: Exception) {
            historyError = "Could not save the recording scan history: " +
                (error.message ?: error.javaClass.simpleName)
            accessErrors.add(historyError)
        }

        val fileMaps = recordings.values.map(RecordingMetadata::toMap)
        val newFileMaps = recordings.values
            .filter(RecordingMetadata::isNew)
            .map(RecordingMetadata::toMap)
        return mapOf(
            "folderName" to check.folderName,
            "folderAccessible" to true,
            "persistedReadPermission" to check.persistedReadPermission,
            "permissionStatus" to check.permissionStatus,
            "baselineEstablished" to (previousIds != null || historyError == null),
            "files" to fileMaps,
            "newRecordings" to newFileMaps,
            "audioFileCount" to fileMaps.size,
            "readableAudioFileCount" to recordings.values.count { it.readable },
            "accessErrors" to accessErrors,
        )
    }

    fun forgetFolder(treeUri: String?): Map<String, Any?> {
        if (treeUri.isNullOrBlank()) {
            return mapOf(
                "success" to false,
                "error" to "There is no selected folder to forget.",
            )
        }
        try {
            folderAccess.releasePersistedReadPermission(treeUri)
        } catch (error: SecurityException) {
            return mapOf(
                "success" to false,
                "error" to (
                    error.message ?: "Android denied release of folder access."
                    ),
            )
        } catch (error: IllegalArgumentException) {
            return mapOf(
                "success" to false,
                "error" to (
                    error.message ?: "Android rejected the selected folder URI."
                    ),
            )
        }
        history.forget(treeUri)
        return mapOf("success" to true)
    }

    private fun inspectFolderAccess(treeUri: String?): FolderAccessCheck {
        if (treeUri.isNullOrBlank()) {
            return FolderAccessCheck(
                folderAccessible = false,
                persistedReadPermission = false,
                folderName = null,
                permissionStatus = "No folder selected",
                rootDocumentId = null,
                accessErrors = listOf("Select a folder to check recording access."),
            )
        }

        val rootDocumentId = try {
            folderAccess.rootDocumentId(treeUri)
        } catch (error: Exception) {
            return inaccessibleCheck(
                treeUri,
                "The saved folder URI is invalid: " +
                    (error.message ?: error.javaClass.simpleName),
            )
        }
        if (rootDocumentId.isNullOrBlank()) {
            return inaccessibleCheck(
                treeUri,
                "The saved URI is not an accessible document folder.",
            )
        }

        val persisted = try {
            folderAccess.hasPersistedReadPermission(treeUri)
        } catch (error: Exception) {
            return inaccessibleCheck(
                treeUri,
                "Could not verify the saved folder permission: " +
                    (error.message ?: error.javaClass.simpleName),
            )
        }
        val accessWarnings = mutableListOf<String>()
        val name = try {
            folderAccess.folderName(treeUri, rootDocumentId)
        } catch (error: Exception) {
            accessWarnings.add(
                "The selected folder name could not be read: " +
                    (error.message ?: error.javaClass.simpleName),
            )
            null
        }
        return try {
            folderAccess.listChildren(treeUri, rootDocumentId)
            FolderAccessCheck(
                folderAccessible = true,
                persistedReadPermission = persisted,
                folderName = name,
                permissionStatus = if (persisted) {
                    "Persisted read access"
                } else {
                    "Read access is not persisted and may not survive restart"
                },
                rootDocumentId = rootDocumentId,
                accessErrors = accessWarnings,
            )
        } catch (error: SecurityException) {
            inaccessibleCheck(
                treeUri,
                "Folder access was denied or revoked: " +
                    (error.message ?: "permission error"),
            )
        } catch (error: Exception) {
            inaccessibleCheck(
                treeUri,
                "The selected folder could not be read: " +
                    (error.message ?: error.javaClass.simpleName),
            )
        }
    }

    private fun inaccessibleCheck(
        treeUri: String,
        error: String,
    ) = FolderAccessCheck(
        folderAccessible = false,
        persistedReadPermission = try {
            folderAccess.hasPersistedReadPermission(treeUri)
        } catch (_: Exception) {
            false
        },
        folderName = null,
        permissionStatus = "Unavailable or revoked",
        rootDocumentId = null,
        accessErrors = listOf(error),
    )

    private fun emptyScan(check: FolderAccessCheck): Map<String, Any?> =
        mapOf(
            "folderName" to check.folderName,
            "folderAccessible" to check.folderAccessible,
            "persistedReadPermission" to check.persistedReadPermission,
            "permissionStatus" to check.permissionStatus,
            "baselineEstablished" to false,
            "files" to emptyList<Map<String, Any?>>(),
            "newRecordings" to emptyList<Map<String, Any?>>(),
            "audioFileCount" to 0,
            "readableAudioFileCount" to 0,
            "accessErrors" to check.accessErrors,
        )

    private fun inspectRecording(
        stableId: String,
        documentUri: String,
        entry: RecordingDocument,
    ): RecordingMetadata {
        val metadataErrors = mutableListOf<String>()
        if (entry.sizeBytes != null && entry.sizeBytes < 0L) {
            metadataErrors.add("The provider returned an invalid file size.")
        }
        if (entry.lastModifiedMs != null && entry.lastModifiedMs < 0L) {
            metadataErrors.add("The provider returned an invalid modified time.")
        }

        var readable = false
        var readError: String? = null
        try {
            readable = folderAccess.isReadable(documentUri)
            if (!readable) {
                readError = "The provider did not return a readable file descriptor."
            }
        } catch (error: Exception) {
            readError = error.message ?: error.javaClass.simpleName
        }

        var duration: Long? = null
        var durationError: String? = null
        if (readable) {
            try {
                val extractedDuration = folderAccess.durationMs(documentUri)
                if (extractedDuration != null && extractedDuration < 0L) {
                    metadataErrors.add("The provider returned invalid duration metadata.")
                } else {
                    duration = extractedDuration
                }
            } catch (error: Exception) {
                durationError = error.message ?: error.javaClass.simpleName
            }
        } else {
            durationError = "Duration was not attempted because the file was unreadable."
        }

        return RecordingMetadata(
            stableId = stableId,
            documentUri = documentUri,
            name = entry.name,
            mimeType = entry.mimeType,
            sizeBytes = entry.sizeBytes?.takeIf { it >= 0L },
            lastModifiedMs = entry.lastModifiedMs?.takeIf { it > 0L },
            durationMs = duration,
            readable = readable,
            readError = readError,
            durationError = durationError,
            metadataErrors = metadataErrors,
        )
    }

    private data class FolderAccessCheck(
        val folderAccessible: Boolean,
        val persistedReadPermission: Boolean,
        val folderName: String?,
        val permissionStatus: String,
        val rootDocumentId: String?,
        val accessErrors: List<String>,
    ) {
        fun toMap(): Map<String, Any?> = mapOf(
            "folderAccessible" to folderAccessible,
            "persistedReadPermission" to persistedReadPermission,
            "folderName" to folderName,
            "permissionStatus" to permissionStatus,
            "accessErrors" to accessErrors,
        )
    }

    private data class RecordingMetadata(
        val stableId: String,
        val documentUri: String,
        val name: String?,
        val mimeType: String?,
        val sizeBytes: Long?,
        val lastModifiedMs: Long?,
        val durationMs: Long?,
        val readable: Boolean,
        val readError: String?,
        val durationError: String?,
        val metadataErrors: List<String>,
        val isNew: Boolean = false,
    ) {
        fun toMap(): Map<String, Any?> = mapOf(
            "fileId" to stableId,
            "documentUri" to documentUri,
            "name" to name,
            "mimeType" to mimeType,
            "sizeBytes" to sizeBytes,
            "lastModifiedMs" to lastModifiedMs,
            "durationMs" to durationMs,
            "readable" to readable,
            "readError" to readError,
            "durationError" to durationError,
            "metadataErrors" to metadataErrors,
            "isNew" to isNew,
        )
    }
}

private class SafRecordingFolderAccess(
    private val context: Context,
) : RecordingFolderAccess {
    private val contentResolver = context.contentResolver

    override fun rootDocumentId(treeUri: String): String? {
        val uri = Uri.parse(treeUri)
        if (uri.scheme != "content" || !DocumentsContract.isTreeUri(uri)) return null
        return DocumentsContract.getTreeDocumentId(uri)
    }

    override fun folderName(treeUri: String, documentId: String): String? {
        val uri = DocumentsContract.buildDocumentUriUsingTree(
            Uri.parse(treeUri),
            documentId,
        )
        contentResolver.query(
            uri,
            arrayOf(Document.COLUMN_DISPLAY_NAME),
            null,
            null,
            null,
        )?.use { cursor ->
            if (!cursor.moveToFirst()) return null
            val nameColumn = cursor.getColumnIndex(Document.COLUMN_DISPLAY_NAME)
            if (nameColumn < 0 || cursor.isNull(nameColumn)) return null
            return cursor.getString(nameColumn)
        }
        return null
    }

    override fun listChildren(
        treeUri: String,
        documentId: String,
    ): List<RecordingDocument> {
        val childrenUri = DocumentsContract.buildChildDocumentsUriUsingTree(
            Uri.parse(treeUri),
            documentId,
        )
        val cursor = contentResolver.query(
            childrenUri,
            arrayOf(
                Document.COLUMN_DOCUMENT_ID,
                Document.COLUMN_DISPLAY_NAME,
                Document.COLUMN_MIME_TYPE,
                Document.COLUMN_SIZE,
                Document.COLUMN_LAST_MODIFIED,
            ),
            null,
            null,
            null,
        ) ?: throw IOException("The folder provider returned no file listing.")

        return cursor.use {
            val idColumn = it.getColumnIndex(Document.COLUMN_DOCUMENT_ID)
            if (idColumn < 0) {
                throw IOException("The folder provider did not return document IDs.")
            }
            val nameColumn = it.getColumnIndex(Document.COLUMN_DISPLAY_NAME)
            val mimeColumn = it.getColumnIndex(Document.COLUMN_MIME_TYPE)
            val sizeColumn = it.getColumnIndex(Document.COLUMN_SIZE)
            val modifiedColumn = it.getColumnIndex(Document.COLUMN_LAST_MODIFIED)
            buildList {
                while (it.moveToNext()) {
                    add(
                        RecordingDocument(
                            documentId = if (it.isNull(idColumn)) null else it.getString(idColumn),
                            name = nameColumn.stringOrNull(it),
                            mimeType = mimeColumn.stringOrNull(it),
                            sizeBytes = sizeColumn.longOrNull(it),
                            lastModifiedMs = modifiedColumn.longOrNull(it),
                        ),
                    )
                }
            }
        }
    }

    override fun documentUri(treeUri: String, documentId: String): String =
        DocumentsContract.buildDocumentUriUsingTree(
            Uri.parse(treeUri),
            documentId,
        ).toString()

    override fun hasPersistedReadPermission(treeUri: String): Boolean {
        val uri = Uri.parse(treeUri)
        return contentResolver.persistedUriPermissions.any {
            it.uri == uri && it.isReadPermission
        }
    }

    override fun takePersistableReadPermission(treeUri: String) {
        contentResolver.takePersistableUriPermission(
            Uri.parse(treeUri),
            Intent.FLAG_GRANT_READ_URI_PERMISSION,
        )
    }

    override fun releasePersistedReadPermission(treeUri: String) {
        val uri = Uri.parse(treeUri)
        if (hasPersistedReadPermission(treeUri)) {
            contentResolver.releasePersistableUriPermission(
                uri,
                Intent.FLAG_GRANT_READ_URI_PERMISSION,
            )
        }
    }

    override fun isReadable(documentUri: String): Boolean {
        val descriptor = contentResolver.openFileDescriptor(Uri.parse(documentUri), "r")
            ?: return false
        descriptor.use { return true }
    }

    override fun durationMs(documentUri: String): Long? {
        val retriever = MediaMetadataRetriever()
        try {
            retriever.setDataSource(context, Uri.parse(documentUri))
            return retriever
                .extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)
                ?.toLongOrNull()
        } finally {
            retriever.release()
        }
    }

    override fun openDocument(documentUri: String) =
        contentResolver.openInputStream(Uri.parse(documentUri))
            ?: throw IOException("Android could not open the selected recording.")

    private fun Int.stringOrNull(cursor: android.database.Cursor): String? =
        takeIf { it >= 0 && !cursor.isNull(it) }?.let(cursor::getString)

    private fun Int.longOrNull(cursor: android.database.Cursor): Long? =
        takeIf { it >= 0 && !cursor.isNull(it) }?.let(cursor::getLong)
}

private class SharedPreferencesRecordingScanHistory(
    context: Context,
) : RecordingScanHistory {
    private val preferences = context.getSharedPreferences(
        "crm_recording_scan_history",
        Context.MODE_PRIVATE,
    )

    override fun read(treeUri: String): Set<String>? =
        preferences.getStringSet(historyKey(treeUri), null)?.toSet()

    override fun write(treeUri: String, fileIds: Set<String>) {
        check(
            preferences.edit()
                .putStringSet(historyKey(treeUri), fileIds.toSet())
                .commit(),
        ) { "Recording scan history could not be saved." }
    }

    override fun forget(treeUri: String) {
        check(preferences.edit().remove(historyKey(treeUri)).commit()) {
            "Recording scan history could not be cleared."
        }
    }

    private fun historyKey(treeUri: String): String =
        "files_${RecordingFileSupport.stableFileId(treeUri)}"
}
