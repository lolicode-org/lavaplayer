cmake_minimum_required(VERSION 3.10)
project(lavaplayer-natives C)

# Sub-libraries must be static; connector overrides this with explicit SHARED.
set(BUILD_SHARED_LIBS OFF)

# libogg, libvorbis, libopus, and libmpg123 are prebuilt into libs/64/ by scripts/build-deps.sh.
add_subdirectory(samplerate)
add_subdirectory(fdk-aac)
add_subdirectory(connector)
