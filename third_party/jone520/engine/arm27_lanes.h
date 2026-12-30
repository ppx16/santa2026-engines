// Modified for Stage 27 Apple arm64. Based on fleongg V2, Apache 2.0. See ../NOTICE.md.
#pragma once
// Native Apple clang operations for the eight-lane subset used by gcg.
// Unsigned lane arithmetic wraps; comparison and absolute-value use signed bits.
using Z=u64 __attribute__((ext_vector_type(8)));
using I8=long __attribute__((ext_vector_type(8)));
using ZD=double __attribute__((ext_vector_type(8)));
using M8=uint8_t;
inline void* _mm_malloc(size_t n,size_t a){void* p=nullptr;if(posix_memalign(&p,a,n))abort();return p;}
#define _mm_free free
#define _mm_prefetch(p,h) __builtin_prefetch(p)
inline u64 _pdep_u64(u64 x,u64 bits){u64 y=0;while(x&&bits){if(x&1)y|=bits&-bits;x>>=1;bits&=bits-1;}return y;}
#define _mm512_setzero_si512() Z{}
inline Z _mm512_set1_epi64(u64 x){return Z{}+x;}
inline ZD _mm512_set1_pd(double x){return ZD{}+x;}
inline Z _mm512_loadu_si512(const void*p){Z a;memcpy(&a,p,64);return a;}
inline ZD _mm512_loadu_pd(const void*p){ZD a;memcpy(&a,p,64);return a;}
inline void _mm512_storeu_si512(void*p,Z a){memcpy(p,&a,64);}
#define _mm512_load_si512 _mm512_loadu_si512
#define _mm512_load_pd _mm512_loadu_pd
#define _mm512_store_si512 _mm512_storeu_si512
#define _mm512_add_epi64(x,y) ((x)+(y))
#define _mm512_sub_epi64(x,y) ((x)-(y))
#define _mm512_mullo_epi64(x,y) ((x)*(y))
#define _mm512_or_si512(x,y) ((x)|(y))
#define _mm512_and_si512(x,y) ((x)&(y))
#define _mm512_andnot_si512(x,y) (~(x)&(y))
#define _mm512_xor_si512(x,y) ((x)^(y))
#define _mm512_srli_epi64(x,n) ((x)>>(n))
inline Z _mm512_abs_epi64(Z a){return ((I8)a<0)?-a:a;}
inline M8 pack8(I8 x){
    using B8=uint8_t __attribute__((ext_vector_type(8)));
    B8 z=__builtin_convertvector(x,B8)&B8{1,2,4,8,16,32,64,128};
    return __builtin_reduce_add(z);
}
inline I8 expand8(M8 k){return (Z{1,2,4,8,16,32,64,128}&u64(k))!=0;}
#define _mm512_cmplt_epi64_mask(x,y) pack8((I8)(x)<(I8)(y))
#define _mm512_mask_cmpgt_epi64_mask(k,x,y) ((k)&pack8((I8)(x)>(I8)(y)))
#define _mm512_mask_cmpge_epi64_mask(k,x,y) ((k)&pack8((I8)(x)>=(I8)(y)))
#define _mm512_mask_cmple_epi64_mask(k,x,y) ((k)&pack8((I8)(x)<=(I8)(y)))
#define _mm512_mask_cmpeq_epi64_mask(k,x,y) ((k)&pack8((x)==(y)))
#define _mm512_mask_cmpneq_epi64_mask(k,x,y) ((k)&pack8((x)!=(y)))
#define _mm512_test_epi64_mask(x,y) pack8(((x)&(y))!=0)
#define _mm512_testn_epi64_mask(x,y) pack8(((x)&(y))==0)
#define _mm512_mask_mov_epi64(a,k,b) (expand8(k)?(b):(a))
#define _mm512_mask_mov_pd(a,k,b) (expand8(k)?(b):(a))
#define _mm512_maskz_set1_epi64(k,x) ((Z)expand8(k)&(u64)(x))
inline Z _mm512_maskz_compress_epi64(M8 k,Z a){if(k==255)return a;Z b{};int j=0;while(k){b[j++]=a[__builtin_ctz(k)];k&=k-1;}return b;}
inline Z _mm512_ternarylogic_epi64(Z a,Z b,Z c,int code){
 switch(code){case 0x08:return ~a&b&c;case 0xf8:return a|(b&c);case 0xf4:return a|(b&~c);case 0xf5:return a|~c;default:abort();}
}
#define _mm512_mul_pd(a,b) ((a)*(b))
#define _mm512_div_pd(a,b) ((a)/(b))
#define _mm512_sub_pd(a,b) ((a)-(b))
#define _mm512_mask_mul_pd(a,k,x,y) (expand8(k)?(x)*(y):(a))
#define _mm512_abs_pd(a) __builtin_elementwise_abs(a)
#define _mm512_roundscale_pd(a,c) __builtin_elementwise_nearbyint(a)
#define _mm512_mask_cmp_pd_mask(k,a,b,c) ((k)&pack8((I8)((a)<=(b))))
#define _mm512_cvtepi64_pd(a) __builtin_convertvector((I8)(a),ZD)
#define _mm512_cvttpd_epi64(a) ((Z)__builtin_convertvector((a),I8))
#define _mm512_cvtpd_epi64(a) _mm512_cvttpd_epi64(__builtin_elementwise_nearbyint(a))
static inline u32 fltWord(u64,int,u32&);
static inline unsigned flt8(const u32*f,int fw,Z h){unsigned k=0;for(int i=0;i<8;i++){u32 bits;u32 idx=fltWord(h[i],fw,bits);k|=((f[idx]&bits)==bits)<<i;}return k;}
static inline unsigned flt16(const u32*f,int fw,Z x,Z y){return flt8(f,fw,x)|(flt8(f,fw,y)<<8);}
static inline void fltSet16(u32*f,int fw,Z x,Z y,int n){
    if(n==16) {
        #pragma clang loop unroll(full)
        for(int i=0;i<16;i++){u32 b;u32 j=fltWord(i<8?x[i]:y[i-8],fw,b);f[j]|=b;}
        return;
    }
    for(int i=0;i<n;i++){u32 b;u32 j=fltWord(i<8?x[i]:y[i-8],fw,b);f[j]|=b;}
}
