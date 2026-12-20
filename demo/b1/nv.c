#include <libavcodec/avcodec.h>
#include <libavutil/opt.h>
#include <string.h>
static AVCodecContext *ctx;
static AVFrame *f;
static AVPacket *pkt;
void finish(void){ av_frame_free(&f); av_packet_free(&pkt); avcodec_free_context(&ctx); }
int start(int w,int h,int mb,int fps){
 const AVCodec *codec=avcodec_find_encoder_by_name("h264_nvenc");
 if(!codec)return -1;
 if(ctx || w<1 || h<1 || w>3840 || h>2160 || fps<1 || fps>60 || mb<1 || mb>100)return -4;
 ctx=avcodec_alloc_context3(codec); f=av_frame_alloc(); pkt=av_packet_alloc();
 if(!ctx||!f||!pkt)return -2;
 ctx->width=w;ctx->height=h;ctx->pix_fmt=AV_PIX_FMT_BGR0;
 ctx->time_base=(AVRational){1,fps};ctx->framerate=(AVRational){fps,1};
 ctx->bit_rate=mb*1000000;ctx->rc_max_rate=ctx->bit_rate;ctx->rc_buffer_size=ctx->bit_rate/5;
 ctx->gop_size=2*fps;ctx->max_b_frames=0;ctx->flags |= AV_CODEC_FLAG_LOW_DELAY;
 AVDictionary *o=NULL;
 av_dict_set(&o,"preset","p4",0);av_dict_set(&o,"tune","ull",0);
 av_dict_set(&o,"rc","vbr",0);av_dict_set(&o,"profile","high",0);
 av_dict_set(&o,"zerolatency","1",0);av_dict_set(&o,"delay","0",0);
 int ret=avcodec_open2(ctx,codec,&o); av_dict_free(&o);
 if(ret<0)return ret;
 f->width=w;f->height=h;f->format=ctx->pix_fmt;
 return av_frame_get_buffer(f,32);
}
int encode(const char* b,int len,int seq,const uint8_t **p,int *key){
 if(!ctx || len!=ctx->width*ctx->height*4)return -1;
 if(av_frame_make_writable(f)<0)return -2;
 for(int i=0;i<ctx->height;i++)memcpy(f->data[0]+i*f->linesize[0],b+i*ctx->width*4,ctx->width*4);
 f->pts=seq;
 int r=avcodec_send_frame(ctx,f); if(r<0)return r;
 av_packet_unref(pkt);r=avcodec_receive_packet(ctx,pkt); if(r<0)return r;
 if(pkt->pts!=seq)return -3;
 *key=pkt->flags&AV_PKT_FLAG_KEY;*p=pkt->data;return pkt->size;
}
