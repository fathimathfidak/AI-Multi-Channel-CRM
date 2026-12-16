package com.aimultichannelcrm.ai_multi_channel_crm

import java.io.ByteArrayInputStream
import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordingDetectionServiceTest {
    @Test
    fun recognizesSupportedMimeTypesAndExtensionsButRejectsUnsupportedFiles() {
        assertTrue(RecordingFileSupport.isAudioFile("call.mp3", null))
        assertTrue(RecordingFileSupport.isAudioFile("CALL.3GP", null))
        assertTrue(RecordingFileSupport.isAudioFile("unknown.bin", "audio/aac"))
        assertFalse(RecordingFileSupport.isAudioFile("call.txt", "text/plain"))
        assertFalse(RecordingFileSupport.isAudioFile("call.flv", null))
    }

    @Test
    fun stableFileIdIsDeterministicAndDocumentSpecific() {
        val first = RecordingFileSupport.stableFileId("content://provider/document/1")
        assertEquals(
            first,
            RecordingFileSupport.stableFileId("content://provider/document/1"),
        )
        assertNotEquals(
            first,
            RecordingFileSupport.stableFileId("content://provider/document/2"),
        )
    }

    @Test
    fun firstScanEstablishesBaselineAndLaterScansReportEachNewFileOnce() {
        val access = FakeFolderAccess()
        val history = FakeScanHistory()
        access.addFile("first", "call1.m4a")
        val service = RecordingDetectionService(access, history)

        val firstScan = service.scanRecordings(TEST_TREE)
        assertEquals(true, firstScan["baselineEstablished"])
        assertEquals(0, recordings(firstScan).count { it["isNew"] == true })

        val repeatedScan = service.scanRecordings(TEST_TREE)
        assertEquals(0, recordings(repeatedScan).count { it["isNew"] == true })

        access.addFile("second", "call2.amr")
        val newScan = service.scanRecordings(TEST_TREE)
        assertEquals(1, recordings(newScan).count { it["isNew"] == true })
        assertEquals(1, (newScan["newRecordings"] as List<*>).size)

        val afterNewScan = service.scanRecordings(TEST_TREE)
        assertEquals(0, recordings(afterNewScan).count { it["isNew"] == true })
    }

    @Test
    fun renamingAnExistingDocumentDoesNotReportItAsNewAgain() {
        val access = FakeFolderAccess()
        access.addFile("same-document", "first-name.wav")
        val service = RecordingDetectionService(access, FakeScanHistory())

        service.scanRecordings(TEST_TREE)
        access.renameFile("same-document", "updated-name.wav")
        val result = service.scanRecordings(TEST_TREE)

        assertEquals(0, (result["newRecordings"] as List<*>).size)
        assertEquals("updated-name.wav", recordings(result).single()["name"])
    }

    @Test
    fun scansNestedFolders() {
        val access = FakeFolderAccess()
        access.addFolder("nested")
        access.addFile("nested-file", "nested-call.3gp", parentId = "nested")

        val result = RecordingDetectionService(
            access,
            FakeScanHistory(),
        ).scanRecordings(TEST_TREE)

        assertEquals(1, result["audioFileCount"])
        assertEquals("nested-call.3gp", recordings(result).single()["name"])
    }

    @Test
    fun emptyFolderIsAccessibleAndEstablishesBaseline() {
        val result = RecordingDetectionService(
            FakeFolderAccess(),
            FakeScanHistory(),
        ).scanRecordings(TEST_TREE)

        assertEquals(true, result["folderAccessible"])
        assertEquals(true, result["baselineEstablished"])
        assertEquals(0, result["audioFileCount"])
        assertEquals(emptyList<Any>(), result["files"])
    }

    @Test
    fun missingOrRevokedFolderPermissionReturnsAnActionableAccessError() {
        val access = FakeFolderAccess().apply {
            persistedPermission = false
            rootAccessRevoked = true
        }
        val result = RecordingDetectionService(
            access,
            FakeScanHistory(),
        ).checkFolderAccess(TEST_TREE)

        assertEquals(false, result["folderAccessible"])
        assertEquals(false, result["persistedReadPermission"])
        assertTrue((result["accessErrors"] as List<*>).isNotEmpty())
    }

    @Test
    fun nonPersistedTemporaryAccessIsClearlyReported() {
        val access = FakeFolderAccess().apply {
            persistedPermission = false
        }
        val result = RecordingDetectionService(
            access,
            FakeScanHistory(),
        ).checkFolderAccess(TEST_TREE)

        assertEquals(true, result["folderAccessible"])
        assertEquals(false, result["persistedReadPermission"])
        assertTrue(
            (result["permissionStatus"] as String).contains("not persisted"),
        )
    }

    @Test
    fun unreadableFilesAndInvalidMetadataAreReturnedWithoutFailingTheScan() {
        val access = FakeFolderAccess()
        access.addFile(
            id = "unreadable",
            name = null,
            mimeType = "audio/aac",
            sizeBytes = -1,
            lastModifiedMs = -1,
            readable = false,
        )
        val result = RecordingDetectionService(
            access,
            FakeScanHistory(),
        ).scanRecordings(TEST_TREE)
        val file = recordings(result).single()

        assertEquals(true, result["folderAccessible"])
        assertNull(file["name"])
        assertNull(file["sizeBytes"])
        assertNull(file["lastModifiedMs"])
        assertEquals(false, file["readable"])
        assertNotNull(file["readError"])
        assertNotNull(file["durationError"])
        assertEquals(2, (file["metadataErrors"] as List<*>).size)
    }

    @Test
    fun invalidDurationMetadataIsReportedWithoutFailingTheScan() {
        val access = FakeFolderAccess().apply {
            durationResult = -1L
        }
        access.addFile("invalid-duration", "call.wav")

        val result = RecordingDetectionService(
            access,
            FakeScanHistory(),
        ).scanRecordings(TEST_TREE)
        val file = recordings(result).single()

        assertNull(file["durationMs"])
        assertTrue(
            (file["metadataErrors"] as List<*>)
                .any { "$it".contains("duration") },
        )
    }

    @Test
    fun invalidFolderUriReturnsUnavailableInsteadOfScanningArbitraryPaths() {
        val result = RecordingDetectionService(
            FakeFolderAccess(),
            FakeScanHistory(),
        ).checkFolderAccess("file:///storage/emulated/0")

        assertEquals(false, result["folderAccessible"])
        assertEquals("Unavailable or revoked", result["permissionStatus"])
    }

    @Test
    fun preparesUploadFromAuthorizedSafDocumentIntoPrivateTemporaryFile() {
        val access = FakeFolderAccess()
        access.addFile("upload", "call.mp3")
        val transferDirectory = Files.createTempDirectory("recording-transfer").toFile()
        try {
            val service = RecordingDetectionService(
                access,
                FakeScanHistory(),
                transferDirectory,
            )
            val documentUri = access.documentUri(TEST_TREE, "upload")
            val result = service.prepareRecordingUpload(
                TEST_TREE,
                documentUri,
                RecordingFileSupport.stableFileId(documentUri),
            )
            val copiedFile = File(result["filePath"] as String)

            assertEquals(6L, result["sizeBytes"])
            assertArrayEquals(byteArrayOf(1, 2, 3, 4, 5, 6), copiedFile.readBytes())
            assertEquals(true, service.releaseRecordingTransfer(result["transferId"] as String)["success"])
            assertFalse(copiedFile.exists())
        } finally {
            transferDirectory.deleteRecursively()
        }
    }

    @Test(expected = IllegalStateException::class)
    fun uploadPreparationRequiresPersistedFolderPermission() {
        val access = FakeFolderAccess().apply { persistedPermission = false }
        access.addFile("upload", "call.mp3")
        val documentUri = access.documentUri(TEST_TREE, "upload")
        val directory = Files.createTempDirectory("recording-transfer").toFile()
        try {
            RecordingDetectionService(
                access,
                FakeScanHistory(),
                directory,
            ).prepareRecordingUpload(
                TEST_TREE,
                documentUri,
                RecordingFileSupport.stableFileId(documentUri),
            )
        } finally {
            directory.deleteRecursively()
        }
    }

    @Test(expected = java.io.IOException::class)
    fun uploadPreparationRejectsDocumentsOutsideTheCurrentScan() {
        val access = FakeFolderAccess()
        access.addFile("upload", "call.mp3")
        val directory = Files.createTempDirectory("recording-transfer").toFile()
        try {
            RecordingDetectionService(
                access,
                FakeScanHistory(),
                directory,
            ).prepareRecordingUpload(
                TEST_TREE,
                "content://other.provider/document/not-selected",
                "a".repeat(64),
            )
        } finally {
            directory.deleteRecursively()
        }
    }

    private fun recordings(result: Map<String, Any?>): List<Map<String, Any?>> =
        (result["files"] as List<*>).map { it as Map<String, Any?> }

    private class FakeFolderAccess : RecordingFolderAccess {
        private val entries = mutableMapOf<String, MutableList<RecordingDocument>>(
            "root" to mutableListOf(),
        )
        private val readable = mutableSetOf<String>()
        private val contents = mutableMapOf<String, ByteArray>()
        var persistedPermission = true
        var rootAccessRevoked = false
        var durationResult: Long? = 1250L

        fun addFile(
            id: String,
            name: String? = "call.mp3",
            mimeType: String? = null,
            sizeBytes: Long? = 12L,
            lastModifiedMs: Long? = 100L,
            readable: Boolean = true,
            parentId: String = "root",
        ) {
            entries.getOrPut(parentId) { mutableListOf() }.add(
                RecordingDocument(
                    documentId = id,
                    name = name,
                    mimeType = mimeType,
                    sizeBytes = sizeBytes,
                    lastModifiedMs = lastModifiedMs,
                ),
            )
            if (readable) {
                val uri = documentUri(TEST_TREE, id)
                this.readable.add(uri)
                contents[uri] = byteArrayOf(1, 2, 3, 4, 5, 6)
            }
        }

        fun addFolder(id: String) {
            entries.getValue("root").add(
                RecordingDocument(
                    documentId = id,
                    name = id,
                    mimeType = android.provider.DocumentsContract.Document.MIME_TYPE_DIR,
                    sizeBytes = null,
                    lastModifiedMs = null,
                ),
            )
            entries[id] = mutableListOf()
        }

        fun renameFile(id: String, newName: String) {
            val rootEntries = entries.getValue("root")
            val entry = rootEntries.single { it.documentId == id }
            rootEntries[rootEntries.indexOf(entry)] = entry.copy(name = newName)
        }

        override fun rootDocumentId(treeUri: String): String? =
            if (treeUri == TEST_TREE) "root" else null

        override fun folderName(treeUri: String, documentId: String): String = "Recordings"

        override fun listChildren(
            treeUri: String,
            documentId: String,
        ): List<RecordingDocument> {
            if (rootAccessRevoked) throw SecurityException("Access revoked")
            return entries[documentId]?.toList() ?: emptyList()
        }

        override fun documentUri(treeUri: String, documentId: String): String =
            "$treeUri/document/$documentId"

        override fun hasPersistedReadPermission(treeUri: String): Boolean =
            persistedPermission

        override fun takePersistableReadPermission(treeUri: String) {
            persistedPermission = true
        }

        override fun releasePersistedReadPermission(treeUri: String) {
            persistedPermission = false
        }

        override fun isReadable(documentUri: String): Boolean =
            documentUri in readable

        override fun durationMs(documentUri: String): Long? = durationResult

        override fun openDocument(documentUri: String) =
            contents[documentUri]?.let(::ByteArrayInputStream)
                ?: throw java.io.IOException("No test document.")
    }

    private class FakeScanHistory : RecordingScanHistory {
        private val scans = mutableMapOf<String, Set<String>>()

        override fun read(treeUri: String): Set<String>? = scans[treeUri]

        override fun write(treeUri: String, fileIds: Set<String>) {
            scans[treeUri] = fileIds.toSet()
        }

        override fun forget(treeUri: String) {
            scans.remove(treeUri)
        }
    }

    private companion object {
        const val TEST_TREE = "content://test.provider/tree/recordings"
    }
}
