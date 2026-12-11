package com.sedmelluq.discord.lavaplayer.natives;

import com.sedmelluq.lava.common.natives.NativeLibraryLoader;

/**
 * Methods for loading the connector library.
 */
public class ConnectorNativeLibLoader {
    private static final NativeLibraryLoader[] loaders = new NativeLibraryLoader[]{
        NativeLibraryLoader.create(ConnectorNativeLibLoader.class, "connector")
    };

    /**
     * Loads the connector library with its dependencies for the current system
     */
    public static void loadConnectorLibrary() {
        for (NativeLibraryLoader loader : loaders) {
            loader.load();
        }
    }
}
