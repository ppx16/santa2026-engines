#pragma once
#include <mach/mach_time.h>
inline unsigned long long __rdtsc(){return mach_absolute_time();}
