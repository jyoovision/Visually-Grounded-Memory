// 앱 하나의 빌드 설정: 이름, 지원하는 안드로이드 버전, 쓰는 라이브러리
plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.vgm.glasses"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.vgm.glasses"
        minSdk = 28     // 안드로이드 9 이상
        targetSdk = 32  // Rokid Glasses의 YodaOS는 안드로이드 12L(API 32) 기반으로 알려져 있다
        versionCode = 1
        versionName = "0.1"
    }

    buildTypes {
        release { isMinifyEnabled = false }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")  // 서버를 기다리는 동안 화면이 멈추지 않게
    implementation("com.squareup.okhttp3:okhttp:4.12.0")                       // 서버와 HTTP로 이야기하기
    // 카메라 녹화는 안드로이드 기본 기능(Camera2 + MediaRecorder)만 쓴다. 라이브러리 필요 없음
}
