// UART controller with runtime-configurable baud rate and TX/RX FIFOs.
//
// Register map (16-bit, word addressed, synchronous bus):
//   0 DATA   W: push byte into TX FIFO      R: RX FIFO head; a read with re=1 pops it
//   1 STATUS R: [0] tx_empty [1] tx_full [2] rx_empty [3] rx_full [4] tx_busy
//               [5] overrun* [6] frame_err* [7] parity_err*   (* sticky, W1C)
//               [12:8] rx_count  (tx_count is in register 4)
//   2 CTRL   RW:[0] tx_en [1] rx_en [2] parity_en [3] parity_odd [4] stop2
//               [5] loopback [6] irq_rx_en [7] irq_tx_en
//               [8] tx_flush (self-clearing) [9] rx_flush (self-clearing)
//   3 BAUD   RW: divisor, baud = f_clk / (16 * BAUD)
//   4 LEVEL  R: [4:0] tx_count  [12:8] rx_count
//
// irq = (irq_rx_en & ~rx_empty) | (irq_tx_en & tx_empty) | any sticky error (if irq_rx_en)
`default_nettype none
module uart_top #(
    parameter FIFO_AW     = 4,          // FIFO depth = 2**FIFO_AW (16)
    parameter DEFAULT_DIV = 16'd27      // 50 MHz / (16*27) = 115 741 baud (+0.47 %)
) (
    input  wire        clk,
    input  wire        rst_n,
    // register bus
    input  wire [2:0]  addr,
    input  wire        we,
    input  wire        re,
    input  wire [15:0] wdata,
    output reg  [15:0] rdata,
    // serial
    input  wire        rxd,
    output wire        txd,
    output wire        irq
);
    // ---------------- registers ----------------
    reg [15:0] div;
    reg        tx_en, rx_en, parity_en, parity_odd, stop2, loopback, irq_rx_en, irq_tx_en;
    reg        tx_flush, rx_flush;
    reg        overrun, frame_err_s, parity_err_s;

    wire wr_data = we & (addr == 3'd0);
    wire wr_stat = we & (addr == 3'd1);
    wire wr_ctrl = we & (addr == 3'd2);
    wire wr_baud = we & (addr == 3'd3);
    wire rd_data = re & (addr == 3'd0);

    // ---------------- datapath ----------------
    wire       tick16;
    wire       tx_empty, tx_full, rx_empty, rx_full;
    wire [FIFO_AW:0] tx_count, rx_count;
    wire [7:0] tx_head, rx_head;
    wire       tx_pop, tx_busy, txd_int;
    wire [7:0] rx_byte;
    wire       rx_valid, rx_ferr, rx_perr;
    wire       rxd_int = loopback ? txd_int : rxd;

    assign txd = loopback ? 1'b1 : txd_int;

    uart_baudgen u_baud (
        .clk(clk), .rst_n(rst_n), .div(div), .restart(wr_baud), .tick16(tick16)
    );

    uart_fifo #(.WIDTH(8), .AW(FIFO_AW)) u_txf (
        .clk(clk), .rst_n(rst_n), .clr(tx_flush),
        .wr_en(wr_data), .wr_data(wdata[7:0]),
        .rd_en(tx_pop), .rd_data(tx_head),
        .empty(tx_empty), .full(tx_full), .count(tx_count)
    );

    uart_tx u_tx (
        .clk(clk), .rst_n(rst_n), .en(tx_en), .tick16(tick16),
        .parity_en(parity_en), .parity_odd(parity_odd), .stop2(stop2),
        .fifo_empty(tx_empty), .fifo_data(tx_head), .fifo_rd(tx_pop),
        .txd(txd_int), .busy(tx_busy)
    );

    uart_rx u_rx (
        .clk(clk), .rst_n(rst_n), .en(rx_en), .tick16(tick16),
        .parity_en(parity_en), .parity_odd(parity_odd), .rxd(rxd_int),
        .data(rx_byte), .valid(rx_valid), .frame_err(rx_ferr), .parity_err(rx_perr)
    );

    uart_fifo #(.WIDTH(8), .AW(FIFO_AW)) u_rxf (
        .clk(clk), .rst_n(rst_n), .clr(rx_flush),
        .wr_en(rx_valid), .wr_data(rx_byte),
        .rd_en(rd_data), .rd_data(rx_head),
        .empty(rx_empty), .full(rx_full), .count(rx_count)
    );

    // ---------------- register writes ----------------
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            div        <= DEFAULT_DIV;
            tx_en      <= 1'b1;  rx_en    <= 1'b1;
            parity_en  <= 1'b0;  parity_odd <= 1'b0;
            stop2      <= 1'b0;  loopback <= 1'b0;
            irq_rx_en  <= 1'b0;  irq_tx_en <= 1'b0;
            tx_flush   <= 1'b0;  rx_flush <= 1'b0;
            overrun    <= 1'b0;  frame_err_s <= 1'b0;  parity_err_s <= 1'b0;
        end else begin
            tx_flush <= 1'b0;
            rx_flush <= 1'b0;
            if (wr_ctrl) begin
                {irq_tx_en, irq_rx_en, loopback, stop2,
                 parity_odd, parity_en, rx_en, tx_en} <= wdata[7:0];
                tx_flush <= wdata[8];
                rx_flush <= wdata[9];
            end
            if (wr_baud) div <= wdata;
            // sticky error flags: set by hardware, cleared by writing 1
            overrun      <= (overrun      & ~(wr_stat & wdata[5])) | (rx_valid & rx_full);
            frame_err_s  <= (frame_err_s  & ~(wr_stat & wdata[6])) | (rx_valid & rx_ferr);
            parity_err_s <= (parity_err_s & ~(wr_stat & wdata[7])) | (rx_valid & rx_perr);
        end
    end

    // ---------------- read mux ----------------
    /* verilator lint_off UNUSEDSIGNAL */
    wire [15:0] cnt_pad_tx = {{(16-FIFO_AW-1){1'b0}}, tx_count};
    wire [15:0] cnt_pad_rx = {{(16-FIFO_AW-1){1'b0}}, rx_count};
    /* verilator lint_on UNUSEDSIGNAL */

    always @(*) begin
        case (addr)
        3'd0: rdata = {8'd0, rx_head};
        3'd1: rdata = {3'd0, cnt_pad_rx[4:0], parity_err_s, frame_err_s, overrun,
                       tx_busy, rx_full, rx_empty, tx_full, tx_empty};
        3'd2: rdata = {8'd0, irq_tx_en, irq_rx_en, loopback, stop2,
                       parity_odd, parity_en, rx_en, tx_en};
        3'd3: rdata = div;
        3'd4: rdata = {3'd0, cnt_pad_rx[4:0], 3'd0, cnt_pad_tx[4:0]};
        default: rdata = 16'd0;
        endcase
    end

    assign irq = (irq_rx_en & (~rx_empty | overrun | frame_err_s | parity_err_s))
               | (irq_tx_en & tx_empty);
endmodule
`default_nettype wire
