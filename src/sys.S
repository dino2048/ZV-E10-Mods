.syntax unified
.arch armv7-a
.arm
.text
.global zvm_sys
.hidden zvm_sys
.type zvm_sys,%function
zvm_sys:
    push {r4-r7}
    mov r7, r0
    mov r0, r1
    mov r1, r2
    mov r2, r3
    add r6, sp, #16
    ldm r6, {r3-r5}
    svc 0
    pop {r4-r7}
    bx lr

.global zvm_clone
.hidden zvm_clone
.type zvm_clone,%function
zvm_clone:
    push {r4,r7}
    mov r1,r0
    ldr r0,=0x50f00
    mov r2,#0
    mov r3,#0
    mov r4,#0
    mov r7,#120
    svc 0
    cmp r0,#0
    beq 1f
    pop {r4,r7}
    bx lr
1:
    bl zvm_worker
    mov r0,#0
    mov r7,#1
    svc 0
    udf 0
.ltorg
.section .note.GNU-stack,"",%progbits
