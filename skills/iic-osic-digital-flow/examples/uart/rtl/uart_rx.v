// UART receiver with 16x oversampling, 2-FF input synchronizer,
// start-bit validation and 3-sample majority vote (ticks 7, 8, 9 of each bit).
// Reports frame (bad stop bit) and parity errors with each received byte.
`default_nettype none
module uart_rx (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       en,
    input  wire       tick16,
    input  wire       parity_en,
    input  wire       parity_odd,
    input  wire       rxd,
    output reg  [7:0] data,
    output reg        valid,      // one-cycle strobe
    output reg        frame_err,  // qualifies valid
    output reg        parity_err  // qualifies valid
);
    localparam S_IDLE = 3'd0, S_START = 3'd1, S_DATA = 3'd2,
               S_PAR  = 3'd3, S_STOP  = 3'd4;

    reg [1:0] sync;
    wire      rx_s = sync[1];

    reg [2:0] state;
    reg [3:0] os;
    reg [2:0] bitn;
    reg [7:0] shreg;
    reg       par;
    reg [2:0] smp;              // samples at ticks 7, 8, 9
    wire      vote = (smp[0] & smp[1]) | (smp[0] & smp[2]) | (smp[1] & smp[2]);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) sync <= 2'b11;
        else        sync <= {sync[0], rxd};
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state      <= S_IDLE;
            os         <= 4'd0;
            bitn       <= 3'd0;
            shreg      <= 8'd0;
            par        <= 1'b0;
            smp        <= 3'b111;
            data       <= 8'd0;
            valid      <= 1'b0;
            frame_err  <= 1'b0;
            parity_err <= 1'b0;
        end else begin
            valid <= 1'b0;
            if (state != S_IDLE && tick16) begin
                os <= os + 4'd1;
                if (os == 4'd7) smp[0] <= rx_s;
                if (os == 4'd8) smp[1] <= rx_s;
                if (os == 4'd9) smp[2] <= rx_s;
            end
            case (state)
            S_IDLE: begin
                if (en && !rx_s) begin       // falling edge of start bit
                    os    <= 4'd0;
                    state <= S_START;
                end
            end
            S_START: begin
                // abort on a glitch: line high again at the middle of the start bit
                if (tick16 && os == 4'd10 && vote) state <= S_IDLE;
                else if (tick16 && os == 4'd15) begin
                    bitn  <= 3'd0;
                    par   <= parity_odd;
                    state <= S_DATA;
                end
            end
            S_DATA: begin
                if (tick16 && os == 4'd15) begin
                    shreg <= {vote, shreg[7:1]};
                    par   <= par ^ vote;
                    bitn  <= bitn + 3'd1;
                    if (bitn == 3'd7) state <= parity_en ? S_PAR : S_STOP;
                end
            end
            S_PAR: begin
                if (tick16 && os == 4'd15) begin
                    par   <= par ^ vote;   // 0 when parity matches
                    state <= S_STOP;
                end
            end
            S_STOP: begin
                // decide in the middle of the stop bit so back-to-back frames are caught
                if (tick16 && os == 4'd10) begin
                    data       <= shreg;
                    valid      <= 1'b1;
                    frame_err  <= ~vote;
                    parity_err <= parity_en & par;
                    state      <= S_IDLE;
                end
            end
            default: state <= S_IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
