// Copyright (c) 2026 Thorben Meier. MIT License.
package de.blitzdiktat.android.speech

import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer

/**
 * Standardmäßig nur der Android-Dienst für geräteinterne Erkennung. Der
 * allgemeine Systemdienst kann Audio online verarbeiten und wird nur nach
 * ausdrücklicher Freigabe gewählt.
 */
class DictationEngine(private val context: Context) {

    interface Listener {
        fun onPartial(text: String)
        /** Ein finales Segment. accumulated = alles bisher Erkannte. */
        fun onSegment(segment: String, accumulated: String)
        /** Erkennung komplett beendet (nach stop() oder Fehler). */
        fun onFinished(accumulated: String)
        fun onError(message: String)
        fun onRms(rms: Float)
    }

    private var recognizer: SpeechRecognizer? = null
    private var listener: Listener? = null
    private var continuous = false
    private var stopping = false
    private var language = "de-DE"
    private val segments = mutableListOf<String>()

    val isActive: Boolean get() = recognizer != null

    fun start(
        listener: Listener,
        continuous: Boolean = false,
        language: String = "de-DE",
        allowOnline: Boolean = false,
    ) {
        if (recognizer != null) return
        val rec = try {
            if (allowOnline) {
                if (!SpeechRecognizer.isRecognitionAvailable(context)) {
                    listener.onError("Keine Spracherkennung auf diesem Gerät verfügbar.")
                    return
                }
                SpeechRecognizer.createSpeechRecognizer(context)
            } else {
                if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S ||
                    !SpeechRecognizer.isOnDeviceRecognitionAvailable(context)
                ) {
                    listener.onError(
                        "Geräteinterne Spracherkennung ist nicht verfügbar. " +
                            "Prüfe das Sprachpaket oder erlaube die Online-Erkennung in den Einstellungen.",
                    )
                    return
                }
                SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
            }
        } catch (_: IllegalStateException) {
            listener.onError("Der gewählte Spracherkennungsdienst konnte nicht gestartet werden.")
            return
        }
        this.listener = listener
        this.continuous = continuous
        this.stopping = false
        this.language = language
        segments.clear()

        recognizer = rec
        rec.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) {}
            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(rmsdB: Float) {
                this@DictationEngine.listener?.onRms(rmsdB)
            }

            override fun onBufferReceived(buffer: ByteArray?) {}
            override fun onEndOfSpeech() {}

            override fun onError(error: Int) {
                if (recognizer !== rec) return
                when (error) {
                    SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT ->
                        if (!stopping && continuous) restart() else finish()
                    SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE, SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED ->
                        fail("Spracherkennung für $language nicht verfügbar. Prüfe das Sprachpaket.")
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS ->
                        fail("Mikrofon-Berechtigung fehlt.")
                    else -> fail("Spracherkennung fehlgeschlagen (Code $error).")
                }
            }

            override fun onPartialResults(partialResults: Bundle?) {
                if (recognizer !== rec) return
                val text = partialResults
                    ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull()
                if (!text.isNullOrBlank()) {
                    this@DictationEngine.listener?.onPartial(text)
                }
            }

            override fun onResults(results: Bundle?) {
                if (recognizer !== rec) return
                val text = results
                    ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull()
                    ?.trim()
                if (!text.isNullOrEmpty()) {
                    segments.add(text)
                    this@DictationEngine.listener?.onSegment(text, accumulated())
                }
                if (continuous && !stopping) restart() else finish()
            }

            override fun onEvent(eventType: Int, params: Bundle?) {}
        })
        rec.startListening(buildIntent())
    }

    /** Beendet die Aufnahme; das letzte Segment wird noch verarbeitet. */
    fun stop() {
        stopping = true
        recognizer?.stopListening()
    }

    /** Bricht sofort ab, ohne Ergebnis. */
    fun cancel() {
        stopping = true
        cleanup()
    }

    private fun accumulated(): String = segments.joinToString(" ").trim()

    private fun restart() {
        recognizer?.startListening(buildIntent())
    }

    private fun finish() {
        val result = accumulated()
        val callback = listener
        cleanup()
        callback?.onFinished(result)
    }

    private fun fail(message: String) {
        val callback = listener
        cleanup()
        callback?.onError(message)
    }

    private fun cleanup() {
        val active = recognizer
        recognizer = null
        listener = null
        active?.destroy()
    }

    private fun buildIntent(): Intent =
        Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(
                RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM,
            )
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, language)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, context.packageName)
            // Großzügige Stille-Timeouts, damit der Recognizer bei kurzen
            // Denkpausen nicht sofort abschließt. Es sind Best-Effort-Hinweise
            // (Google deckelt sie oft) — der eigentliche „nur manuell stoppen"-
            // Effekt kommt aus dem continuous-Neustart in onResults/onError.
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_MINIMUM_LENGTH_MILLIS, 6000)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 8000)
            putExtra(
                RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS,
                8000,
            )
        }
}
