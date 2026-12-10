// Baud-rate generator: one-cycle tick at 16x the baud rate.
//   f_tick = f_clk / div,   baud = f_clk / (16 * div),   div >= 1 (0 acts as 1)
// Down-counter with a pre-registered reload value (div-1), so the timing path is
// a 16-bit zero-detect plus decrement instead of subtract + magnitude compare.
// A write to the divisor (restart) re-phases the counter; the first tick comes
// two cycles later, by which time div_m1 holds the new value.
`default_nettype none
module uart_baudgen (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] div,
    input  wire        restart,
    output reg         tick16
);
    reg [15:0] cnt;
    reg [15:0] div_m1;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) div_m1 <= 16'd0;
        else        div_m1 <= (div == 16'd0) ? 16'd0 : div - 16'd1;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt    <= 16'd1;
            tick16 <= 1'b0;
        end else if (restart) begin
            cnt    <= 16'd1;
            tick16 <= 1'b0;
        end else if (cnt == 16'd0) begin
            cnt    <= div_m1;
            tick16 <= 1'b1;
        end else begin
            cnt    <= cnt - 16'd1;
            tick16 <= 1'b0;
        end
    end
endmodule
`default_nettype wire
