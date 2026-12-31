package io.github.jingyonglee.jchess

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ClipboardClassifierTest {
    @Test
    fun lichessGameUrlVariantsCanonicalizeTo8CharId() {
        val urls = listOf(
            "https://lichess.org/game/n2n6XWUW/white",
            "https://www.lichess.org/game/n2n6XWUW/black#42",
            "https://m.lichess.org/n2n6XWUW/white?a=1",
            "https://lichess.org/n2n6XWUWabcd",
            "https://lichess.org/game/export/n2n6XWUW.pgn",
            "https://lichess.org/embed/n2n6XWUW",
            "https://lichess.org/embed/game/n2n6XWUWabcd",
            "Check this out: https://lichess.org/game/n2n6XWUW/white!",
        )
        for (u in urls) {
            assertEquals("failed on $u", ClipboardKind.LichessGame("n2n6XWUW"), ClipboardClassifier.classify(u))
        }
    }

    @Test
    fun lichessStudyUrlsAndNoBacktrackOnMalformedChapter() {
        assertEquals(ClipboardKind.LichessStudy("ab12CD34", ""), ClipboardClassifier.classify("https://lichess.org/study/ab12CD34"))
        assertEquals(ClipboardKind.LichessStudy("ab12CD34", "ef56GH78"), ClipboardClassifier.classify("https://lichess.org/study/ab12CD34/ef56GH78"))
        assertEquals(ClipboardKind.LichessStudy("ab12CD34", "ef56GH78"), ClipboardClassifier.classify("https://lichess.org/study/embed/ab12CD34/ef56GH78"))
        assertEquals(ClipboardKind.InvalidLink, ClipboardClassifier.classify("https://lichess.org/study/abcdefgh/123456789"))
    }

    @Test
    fun pgnAndFenStayLocalZeroHttp() {
        val pgn = "[Event \"Rated\"]\n[Site \"https://lichess.org/game/n2n6XWUW\"]\n\n1. e4 e5 1-0"
        assertTrue(ClipboardClassifier.classify(pgn) is ClipboardKind.RawNotation)
        val fen = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
        assertEquals(ClipboardKind.RawNotation(fen), ClipboardClassifier.classify(fen))
    }

    @Test
    fun reservedRoutesDeceptiveHostsAndChessComHandledSafely() {
        for (bad in listOf(
            "https://lichess.org/training",
            "https://lichess.org/manifest.json",
            "https://lichess.org/InstantChess.com",
            "https://lichess.org.evil.com/n2n6XWUW",
            "https://lichess.org/n2n6XWUW https://lichess.org/ab12CD34",
        )) {
            assertEquals("should reject $bad", ClipboardKind.InvalidLink, ClipboardClassifier.classify(bad))
        }
        for (cc in listOf(
            "https://www.chess.com/game/live/123456789",
            "https://chess.com/game/daily/987654",
            "https://m.chess.com/live/game/123456789",
            "https://www.chess.com/analysis/game/live/123456789/review",
        )) {
            assertEquals("chess.com link $cc", ClipboardKind.ChessComGameLink, ClipboardClassifier.classify(cc))
        }
        assertFalse(ClipboardClassifier.isValidPgnBody("<html><body>error</body></html>"))
        assertFalse(ClipboardClassifier.isValidPgnBody("   "))
        assertTrue(ClipboardClassifier.isValidPgnBody("[Event \"Test\"]\n\n1. e4 e5 *"))
    }
}
