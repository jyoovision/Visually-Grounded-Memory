// 안드로이드 프로젝트 설정: 라이브러리를 어디서 받을지, 어떤 모듈(app)이 있는지
pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "vgm-glasses"
include(":app")
