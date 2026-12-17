#include "system.h"
#include "SysTick.h"
#include "usart.h"
#include "ov5640.h"
#include "dcmi.h"

// ===================== image capture buffer =====================
// DCMI captures 8-bit camera data, 4 bytes packed per 32-bit word.
// 20K words = 80KB, enough for QVGA(320x240)/VGA(640x480) JPEG frames.
#define JPEG_BUF_WORDS   (20*1024)
__align(4) u32 jpeg_buf[JPEG_BUF_WORDS];
volatile u32 jpeg_data_len = 0;   // captured JPEG length, in WORDS
volatile u8  jpeg_data_ok = 0;    // 0=capturing, 1=ready-to-send, 2=already-sent

// ===================== serial frame protocol =====================
// One JPEG frame is sent as:
//   [0xAA][0x55][len_hi][len_lo][ JPEG data (len bytes) ][checksum]
//   checksum = 8-bit sum of all JPEG data bytes (mod 256)
// The PC side syncs on 0xAA 0x55, reads len, then reads len bytes + checksum.

// DCMI frame-complete callback: stop DMA and record captured length
void jpeg_data_process(void)
{
    if(jpeg_data_ok == 0)
    {
        DMA_Cmd(DMA2_Stream1, DISABLE);
        while(DMA_GetCmdStatus(DMA2_Stream1) != DISABLE) {}
        jpeg_data_len = JPEG_BUF_WORDS - DMA_GetCurrDataCounter(DMA2_Stream1);
        jpeg_data_ok = 1;
    }
    if(jpeg_data_ok == 2)
    {
        DMA2_Stream1->NDTR = JPEG_BUF_WORDS;
        DMA_SetCurrDataCounter(DMA2_Stream1, JPEG_BUF_WORDS);
        DMA_Cmd(DMA2_Stream1, ENABLE);
        jpeg_data_ok = 0;
    }
}

// blocking send one byte over USART1 (serial to PC)
static void uart1_putc(u8 b)
{
    while((USART1->SR & 0x40) == 0) {}   // wait for TXE (bit 6)
    USART1->DR = b;
}

// send one complete JPEG frame over USART1 with header + checksum
static void jpeg_send(void)
{
    u32 i, jpgstart, jpglen, headok;
    u8 *p;
    u8 cks;

    p = (u8 *)jpeg_buf;
    jpgstart = 0;
    jpglen = 0;
    headok = 0;

    if(jpeg_data_len == 0) return;

    // locate SOI (FF D8) and EOI (FF D9), stop at the first EOI
    for(i = 0; i < jpeg_data_len * 4 - 1; i++)
    {
        if((p[i] == 0xFF) && (p[i+1] == 0xD8)) { jpgstart = i; headok = 1; }
        if(headok && (p[i] == 0xFF) && (p[i+1] == 0xD9)) { jpglen = i - jpgstart + 2; break; }
    }
    if(jpglen == 0) return;

    p += jpgstart;

    cks = 0;
    for(i = 0; i < jpglen; i++) cks += p[i];

    uart1_putc(0xAA);
    uart1_putc(0x55);
    uart1_putc((u8)(jpglen >> 8));
    uart1_putc((u8)(jpglen & 0xFF));
    for(i = 0; i < jpglen; i++) uart1_putc(p[i]);
    uart1_putc(cks);
}

// ===================== XCLK (24MHz 时钟) =====================
// 大多数 OV5640 模块自带 24MHz 晶振，不需要 MCU 提供时钟。
// 如果你的模块【没有】晶振，把下面改成 1，并把摄像头 XCLK 脚接到 F407 的 PA8。
#define CAM_XCLK_FROM_MCU 0

#if CAM_XCLK_FROM_MCU
// PA8 (TIM1_CH1) 输出 24MHz
void CAM_XCLK_Init(void)
{
    GPIO_InitTypeDef g;
    TIM_TimeBaseInitTypeDef tb;
    TIM_OCInitTypeDef oc;

    RCC_AHB1PeriphClockCmd(RCC_AHB1Periph_GPIOA, ENABLE);
    RCC_APB2PeriphClockCmd(RCC_APB2Periph_TIM1, ENABLE);

    GPIO_PinAFConfig(GPIOA, GPIO_PinSource8, GPIO_AF_TIM1);
    g.GPIO_Pin = GPIO_Pin_8;
    g.GPIO_Mode = GPIO_Mode_AF;
    g.GPIO_OType = GPIO_OType_PP;
    g.GPIO_Speed = GPIO_Speed_100MHz;
    g.GPIO_PuPd = GPIO_PuPd_UP;
    GPIO_Init(GPIOA, &g);

    tb.TIM_Prescaler = 0;
    tb.TIM_CounterMode = TIM_CounterMode_Up;
    tb.TIM_Period = 6;               // 168MHz / 7 = 24MHz
    tb.TIM_ClockDivision = TIM_CKD_DIV1;
    tb.TIM_RepetitionCounter = 0;
    TIM_TimeBaseInit(TIM1, &tb);

    oc.TIM_OCMode = TIM_OCMode_PWM1;
    oc.TIM_OutputState = TIM_OutputState_Enable;
    oc.TIM_Pulse = 3;
    oc.TIM_OCPolarity = TIM_OCPolarity_High;
    TIM_OC1Init(TIM1, &oc);

    TIM_ARRPreloadConfig(TIM1, ENABLE);
    TIM_CtrlPWMOutputs(TIM1, ENABLE);
    TIM_Cmd(TIM1, ENABLE);
}
#endif

int main(void)
{
    u8 err;

    SysTick_Init(168);                          // 168MHz delay
    NVIC_PriorityGroupConfig(NVIC_PriorityGroup_2);
    USART1_Init(115200);                        // serial JPEG + debug to PC @ 115200

    printf("CAM-F407 OV5640\r\n");

#if CAM_XCLK_FROM_MCU
    CAM_XCLK_Init();                            // PA8 输出 24MHz 时钟
    printf("XCLK=PA8 24MHz\r\n");
#endif

    // init camera, retry until OK
    do {
        err = OV5640_Init();
        if(err) { printf("OV5640 ERR\r\n"); delay_ms(500); }
    } while(err);
    printf("OV5640 OK\r\n");

    // switch to JPEG output + basic image tuning
    OV5640_JPEG_Mode();
    OV5640_Light_Mode(0);           // auto white balance
    OV5640_Color_Saturation(3);     // saturation
    OV5640_Brightness(4);           // brightness
    OV5640_Contrast(3);             // contrast
    OV5640_Sharpness(33);           // auto sharpness

    // DCMI + DMA capture
    My_DCMI_Init();
    DCMI_DMA_Init((u32)&jpeg_buf, JPEG_BUF_WORDS, DMA_MemoryDataSize_Word, DMA_MemoryInc_Enable);

    // output size: QVGA 320x240 (change to 640x480 for VGA)
    OV5640_OutSize_Set(4, 0, 320, 240);

    DCMI_Start();
    printf("streaming...\r\n");

    while(1)
    {
        if(jpeg_data_ok == 1)
        {
            jpeg_send();
            jpeg_data_ok = 2;
        }
    }
}
