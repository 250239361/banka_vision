#include "dcmi.h"

// frame counter (increments every time DCMI captures one frame)
volatile u8 ov_frame = 0;

// defined in main.c
extern void jpeg_data_process(void);

// DCMI frame-complete interrupt
void DCMI_IRQHandler(void)
{
    if(DCMI_GetITStatus(DCMI_IT_FRAME) == SET)
    {
        jpeg_data_process();
        DCMI_ClearITPendingBit(DCMI_IT_FRAME);
        ov_frame++;
    }
}

// Configure DMA2 Stream1 for DCMI -> memory transfer
void DCMI_DMA_Init(u32 DMA_Memory0BaseAddr, u16 DMA_BufferSize, u32 DMA_MemoryDataSize, u32 DMA_MemoryInc)
{
    DMA_InitTypeDef DMA_InitStructure;

    RCC_AHB1PeriphClockCmd(RCC_AHB1Periph_DMA2, ENABLE);
    DMA_DeInit(DMA2_Stream1);
    while(DMA_GetCmdStatus(DMA2_Stream1) != DISABLE) {}

    DMA_InitStructure.DMA_Channel = DMA_Channel_1;                 // DCMI channel
    DMA_InitStructure.DMA_PeripheralBaseAddr = (u32)&DCMI->DR;     // DCMI data register
    DMA_InitStructure.DMA_Memory0BaseAddr = DMA_Memory0BaseAddr;
    DMA_InitStructure.DMA_DIR = DMA_DIR_PeripheralToMemory;
    DMA_InitStructure.DMA_BufferSize = DMA_BufferSize;
    DMA_InitStructure.DMA_PeripheralInc = DMA_PeripheralInc_Disable;
    DMA_InitStructure.DMA_MemoryInc = DMA_MemoryInc;
    DMA_InitStructure.DMA_PeripheralDataSize = DMA_PeripheralDataSize_Word; // 32-bit (4 pixels packed)
    DMA_InitStructure.DMA_MemoryDataSize = DMA_MemoryDataSize;
    DMA_InitStructure.DMA_Mode = DMA_Mode_Circular;
    DMA_InitStructure.DMA_Priority = DMA_Priority_High;
    DMA_InitStructure.DMA_MemoryBurst = DMA_MemoryBurst_Single;
    DMA_InitStructure.DMA_PeripheralBurst = DMA_PeripheralBurst_Single;
    DMA_Init(DMA2_Stream1, &DMA_InitStructure);
}

// Configure DCMI peripheral + GPIO alternate functions
void My_DCMI_Init(void)
{
    GPIO_InitTypeDef GPIO_InitStructure;
    NVIC_InitTypeDef NVIC_InitStructure;
    DCMI_InitTypeDef d;

    RCC_AHB1PeriphClockCmd(RCC_AHB1Periph_GPIOA | RCC_AHB1Periph_GPIOB | RCC_AHB1Periph_GPIOC | RCC_AHB1Periph_GPIOE, ENABLE);
    RCC_AHB2PeriphClockCmd(RCC_AHB2Periph_DCMI, ENABLE);

    // DCMI_HSYNC = PA4, DCMI_PIXCLK = PA6
    GPIO_InitStructure.GPIO_Pin = GPIO_Pin_4 | GPIO_Pin_6;
    GPIO_InitStructure.GPIO_Mode = GPIO_Mode_AF;
    GPIO_InitStructure.GPIO_OType = GPIO_OType_PP;
    GPIO_InitStructure.GPIO_Speed = GPIO_Speed_100MHz;
    GPIO_InitStructure.GPIO_PuPd = GPIO_PuPd_UP;
    GPIO_Init(GPIOA, &GPIO_InitStructure);

    // DCMI_D5 = PB6, DCMI_VSYNC = PB7
    GPIO_InitStructure.GPIO_Pin = GPIO_Pin_6 | GPIO_Pin_7;
    GPIO_Init(GPIOB, &GPIO_InitStructure);

    // DCMI_D0..D4 = PC6, PC7, PC8, PC9, PC11
    GPIO_InitStructure.GPIO_Pin = GPIO_Pin_6 | GPIO_Pin_7 | GPIO_Pin_8 | GPIO_Pin_9 | GPIO_Pin_11;
    GPIO_Init(GPIOC, &GPIO_InitStructure);

    // DCMI_D6 = PE5, DCMI_D7 = PE6
    GPIO_InitStructure.GPIO_Pin = GPIO_Pin_5 | GPIO_Pin_6;
    GPIO_Init(GPIOE, &GPIO_InitStructure);

    GPIO_PinAFConfig(GPIOA, GPIO_PinSource4,  GPIO_AF_DCMI);   // PA4  -> DCMI_HSYNC
    GPIO_PinAFConfig(GPIOA, GPIO_PinSource6,  GPIO_AF_DCMI);   // PA6  -> DCMI_PIXCLK
    GPIO_PinAFConfig(GPIOB, GPIO_PinSource7,  GPIO_AF_DCMI);   // PB7  -> DCMI_VSYNC
    GPIO_PinAFConfig(GPIOC, GPIO_PinSource6,  GPIO_AF_DCMI);   // PC6  -> DCMI_D0
    GPIO_PinAFConfig(GPIOC, GPIO_PinSource7,  GPIO_AF_DCMI);   // PC7  -> DCMI_D1
    GPIO_PinAFConfig(GPIOC, GPIO_PinSource8,  GPIO_AF_DCMI);   // PC8  -> DCMI_D2
    GPIO_PinAFConfig(GPIOC, GPIO_PinSource9,  GPIO_AF_DCMI);   // PC9  -> DCMI_D3
    GPIO_PinAFConfig(GPIOC, GPIO_PinSource11, GPIO_AF_DCMI);   // PC11 -> DCMI_D4
    GPIO_PinAFConfig(GPIOB, GPIO_PinSource6,  GPIO_AF_DCMI);   // PB6  -> DCMI_D5
    GPIO_PinAFConfig(GPIOE, GPIO_PinSource5,  GPIO_AF_DCMI);   // PE5  -> DCMI_D6
    GPIO_PinAFConfig(GPIOE, GPIO_PinSource6,  GPIO_AF_DCMI);   // PE6  -> DCMI_D7

    DCMI_DeInit();
    d.DCMI_CaptureMode      = DCMI_CaptureMode_Continuous;
    d.DCMI_CaptureRate      = DCMI_CaptureRate_All_Frame;
    d.DCMI_ExtendedDataMode = DCMI_ExtendedDataMode_8b;      // 8-bit data
    d.DCMI_HSPolarity       = DCMI_HSPolarity_Low;
    d.DCMI_PCKPolarity      = DCMI_PCKPolarity_Rising;
    d.DCMI_SynchroMode      = DCMI_SynchroMode_Hardware;     // HSYNC + VSYNC
    d.DCMI_VSPolarity       = DCMI_VSPolarity_High;
    DCMI_Init(&d);

    DCMI_ITConfig(DCMI_IT_FRAME, ENABLE);
    DCMI_Cmd(ENABLE);

    NVIC_InitStructure.NVIC_IRQChannel = DCMI_IRQn;
    NVIC_InitStructure.NVIC_IRQChannelPreemptionPriority = 2;
    NVIC_InitStructure.NVIC_IRQChannelSubPriority = 3;
    NVIC_InitStructure.NVIC_IRQChannelCmd = ENABLE;
    NVIC_Init(&NVIC_InitStructure);
}

// start DMA + DCMI capture
void DCMI_Start(void)
{
    DMA_Cmd(DMA2_Stream1, ENABLE);
    DCMI_CaptureCmd(ENABLE);
}

// stop DCMI capture + DMA
void DCMI_Stop(void)
{
    DCMI_CaptureCmd(DISABLE);
    while(DCMI->CR & 0x01) {}
    DMA_Cmd(DMA2_Stream1, DISABLE);
}
