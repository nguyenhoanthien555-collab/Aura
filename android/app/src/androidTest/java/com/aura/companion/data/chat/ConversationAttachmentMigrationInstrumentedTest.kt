package com.aura.companion.data.chat

import android.database.sqlite.SQLiteDatabase
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.UUID

@RunWith(AndroidJUnit4::class)
class ConversationAttachmentMigrationInstrumentedTest {
    @Test
    fun scopedAppendKeepsTheOriginalThreadAndRejectsAnEditedParent() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val store = SqliteConversationStore(context, dbName = "scoped-append-${UUID.randomUUID()}.db")
        val original = store.currentConversation()
        val question = StoredMessage("question", "Một câu hỏi thoại", Author.USER, 1L)
        val answer = StoredMessage("answer", "Một câu trả lời", Author.AURA, 2L)
        assertTrue(store.appendMessage(original.id, original.activeBranchId, question))

        val other = store.createConversation()
        assertTrue(store.appendMessage(original.id, original.activeBranchId, answer, requiredMessageId = question.id))
        assertEquals(other.id, store.currentConversation().id)
        assertTrue(store.read().messages.isEmpty())
        assertEquals(listOf(question, answer), store.readMessages(original.id))
        assertFalse(store.appendMessage(original.id, original.activeBranchId, answer))

        store.branchFromEditedMessage(original.id, question.id, question.copy(id = "edited"))
        val currentBranch = store.conversations.value.single { it.id == original.id }.activeBranchId
        val lateAnswer = answer.copy(id = "late")
        assertFalse(store.appendMessage(original.id, original.activeBranchId, lateAnswer))
        assertFalse(store.appendMessage(original.id, currentBranch, lateAnswer, requiredMessageId = question.id))
        assertEquals(listOf("edited"), store.readMessages(original.id).map(StoredMessage::id))
    }

    @Test
    fun upgradingVersionOneKeepsTheConversationAndLocalAttachment() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val dbName = "attachment-migration-${UUID.randomUUID()}.db"
        val firstStore = SqliteConversationStore(context, dbName = dbName)
        val conversation = firstStore.currentConversation().id
        val message = StoredMessage("message-1", "Ảnh đã lưu", Author.USER, 1L)
        firstStore.write(listOf(message))
        val root = File(context.cacheDir, dbName.removeSuffix(".db"))
        val attachments = AttachmentStore(root)
        val original = attachments.saveJpegBytes(conversation, message.id, byteArrayOf(1, 2, 3), store = firstStore)

        SQLiteDatabase.openDatabase(context.getDatabasePath(dbName).path, null, SQLiteDatabase.OPEN_READWRITE).use {
            it.execSQL("ALTER TABLE attachments DROP COLUMN destination_key")
            it.version = 1
        }

        val migrated = SqliteConversationStore(context, dbName = dbName)
        assertEquals(message, migrated.readMessages(conversation).single())
        val existing = checkNotNull(migrated.getAttachment(original.id))
        assertEquals("AQID", attachments.readAttachmentBase64(existing))
        assertNull(existing.destinationKey)

        migrated.saveAttachment(existing.copy(destinationKey = "direct_web"))
        val reopened = SqliteConversationStore(context, dbName = dbName)
        assertEquals("direct_web", reopened.getAttachment(original.id)?.destinationKey)
    }
}
