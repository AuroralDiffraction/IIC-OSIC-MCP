// UART transmitter: start bit, 8 data bits LSB first, optional parity,
// 1 or 2 stop bits. Pulls bytes from the TX FIFO (first-word-fall-through).
`default_nettype none
module uart_tx (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       en,
    input  wire       tick16,
    input  wire       parity_en,
    input  wire       parity_odd,
    input  wire       stop2,
    input  wire       fifo_empty,
    input  wire [7:0] fifo_data,
    output reg        fifo_rd,
    output reg        txd,
    output wire       busy
);
    localparam S_IDLE = 3'd0, S_START = 3'd1, S_DATA = 3'd2,
               S_PAR  = 3'd3, S_STOP  = 3'd4;

    reg [2:0] state;
    reg [3:0] os;       // oversample counter (16 ticks per bit)
    reg [2:0] bitn;
    reg [7:0] shreg;
    reg       par;
    reg       stopn;

    assign busy = (state != S_IDLE);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state   <= S_IDLE;
            os      <= 4'd0;
            bitn    <= 3'd0;
            shreg   <= 8'd0;
            par     <= 1'b0;
            stopn   <= 1'b0;
            fifo_rd <= 1'b0;
            txd     <= 1'b1;
        end else begin
            fifo_rd <= 1'b0;
            case (state)
            S_IDLE: begin
                txd <= 1'b1;
                if (en && !fifo_empty && !fifo_rd) begin
                    shreg   <= fifo_data;
                    par     <= parity_odd;
                    fifo_rd <= 1'b1;
                    os      <= 4'd0;
                    state   <= S_START;
                end
            end
            S_START: begin
                txd <= 1'b0;
                if (tick16) begin
                    os <= os + 4'd1;
                    if (os == 4'd15) begin
                        bitn  <= 3'd0;
                        state <= S_DATA;
                    end
                end
            end
            S_DATA: begin
                txd <= shreg[0];
                if (tick16) begin
                    os <= os + 4'd1;
                    if (os == 4'd15) begin
                        par   <= par ^ shreg[0];
                        shreg <= {1'b0, shreg[7:1]};
                        bitn  <= bitn + 3'd1;
                        if (bitn == 3'd7)
                            state <= parity_en ? S_PAR : S_STOP;
                        stopn <= 1'b0;
                    end
                end
            end
            S_PAR: begin
                txd <= par;
                if (tick16) begin
                    os <= os + 4'd1;
                    if (os == 4'd15) state <= S_STOP;
                end
            end
            S_STOP: begin
                txd <= 1'b1;
                if (tick16) begin
                    os <= os + 4'd1;
                    if (os == 4'd15) begin
                        if (stop2 && !stopn) stopn <= 1'b1;
                        else                 state <= S_IDLE;
                    end
                end
            end
            default: state <= S_IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
