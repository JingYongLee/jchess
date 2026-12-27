# Keep Blood UI Android View & native JNI entry points
-keep class org.bloodlang.ui.BloodView { *; }
-keep class org.bloodlang.ui.BloodView$* { *; }

# Keep jchess UCI & clipboard JNI bridge registered via RegisterNatives in JNI_OnLoad
-keep class io.github.jingyonglee.jchess.EngineProcessHost {
    public static native <methods>;
}
-keep class io.github.jingyonglee.jchess.EngineProcessHost$Companion {
    public native <methods>;
}
