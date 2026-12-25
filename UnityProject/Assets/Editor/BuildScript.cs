using System;
using System.IO;
using UnityEditor;
using UnityEditor.Build;
using UnityEditor.Build.Reporting;
using UnityEditor.SceneManagement;
using UnityEngine;

/// <summary>Build APK: menu DCV/Build APK hoặc dòng lệnh -executeMethod BuildScript.BuildAndroid -dcvOutput đường_dẫn.apk.</summary>
public static class BuildScript
{
    const string ScenePath = "Assets/DCV/Main.unity";

    [MenuItem("DCV/Build APK")]
    public static void BuildAndroid()
    {
        if (!File.Exists(ScenePath))
            EditorSceneManager.SaveScene(EditorSceneManager.NewScene(NewSceneSetup.DefaultGameObjects, NewSceneMode.Single), ScenePath);
        var args = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(args, "-dcvOutput");
        string output = i >= 0 && i + 1 < args.Length ? args[i + 1] : Path.Combine("Builds", "DCV.apk");
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(output)));

        PlayerSettings.productName = "Đại Cồ Việt";
        PlayerSettings.SetApplicationIdentifier(NamedBuildTarget.Android, "vn.dcv.vanthangvuong");
        PlayerSettings.SetScriptingBackend(NamedBuildTarget.Android, ScriptingImplementation.IL2CPP);
        PlayerSettings.Android.targetArchitectures = AndroidArchitecture.ARM64;
        PlayerSettings.defaultInterfaceOrientation = UIOrientation.LandscapeLeft;
        // Khóa ký lấy từ biến môi trường; không đưa khóa vào repo hay zip.
        var keystore = Environment.GetEnvironmentVariable("DCV_KEYSTORE");
        if (!string.IsNullOrEmpty(keystore))
        {
            PlayerSettings.Android.useCustomKeystore = true;
            PlayerSettings.Android.keystoreName = keystore;
            PlayerSettings.Android.keystorePass = Environment.GetEnvironmentVariable("DCV_KEYSTORE_PASS");
            PlayerSettings.Android.keyaliasName = Environment.GetEnvironmentVariable("DCV_KEY_ALIAS");
            PlayerSettings.Android.keyaliasPass = Environment.GetEnvironmentVariable("DCV_KEY_PASS");
        }
        var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions { scenes = new[] { ScenePath }, locationPathName = output, target = BuildTarget.Android, options = BuildOptions.None });
        bool ok = report.summary.result == BuildResult.Succeeded;
        Debug.Log("Build Finished, Result: " + report.summary.result + " → " + output);
        if (Application.isBatchMode) EditorApplication.Exit(ok ? 0 : 1);
    }
}
