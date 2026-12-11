/*
 * Machine-dependent JNI definitions for cross-compiling Windows targets on
 * non-Windows hosts where $JAVA_HOME/include/win32/jni_md.h is absent.
 * Matches OpenJDK's windows/native/include/jni_md.h ABI.
 */
#ifndef _JAVASOFT_JNI_MD_H_
#define _JAVASOFT_JNI_MD_H_

#ifndef JNIEXPORT
  #define JNIEXPORT __declspec(dllexport)
#endif
#define JNIIMPORT __declspec(dllimport)

/* __stdcall is required on 32-bit x86 Windows and ignored on x64/ARM64. */
#if defined(__i386__) || defined(_M_IX86)
  #define JNICALL __stdcall
#else
  #define JNICALL
#endif

typedef int jint;
typedef long long jlong;
typedef signed char jbyte;

#endif /* !_JAVASOFT_JNI_MD_H_ */
