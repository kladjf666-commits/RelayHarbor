package com.github.kr328.clash.core.bridge;

import kotlinx.coroutines.CompletableDeferred;

/** Java ABI for the unmodified CMFA v2.11.38 native bridge. */
public final class Bridge {
    static { System.loadLibrary("bridge"); }
    public native void nativeInit(String home, String version, int sdk);
    public native void nativeReset();
    public native void nativeNotifyDnsChanged(String dns);
    public native void nativeNotifyInstalledAppChanged(String apps);
    public native void nativeStartTun(int fd, String stack, String gateway, String portal, String dns, TunInterface callback);
    public native void nativeStopTun();
    public native void nativeLoad(CompletableDeferred result, String path);
    public native String nativeQueryGroupNames(boolean selectable);
    public native String nativeQueryGroup(String name, String sort);
    public native void nativeHealthCheck(CompletableDeferred result, String group);
    public native long nativeQueryTrafficTotal();
    public native long nativeQueryTrafficNow();
    public native boolean nativePatchSelector(String group, String value);
    public native String nativeCoreVersion();
}
