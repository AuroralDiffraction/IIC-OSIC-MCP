// Synchronous FIFO, power-of-two depth, registered flags.
// Read data is available combinationally at rd_data when !empty (FWFT).
`default_nettype none
module uart_fifo #(
    parameter WIDTH = 8,
    parameter AW    = 4               // depth = 2**AW
) (
    input  wire             clk,
    input  wire             rst_n,
    input  wire             clr,      // synchronous flush
    input  wire             wr_en,
    input  wire [WIDTH-1:0] wr_data,
    input  wire             rd_en,
    output wire [WIDTH-1:0] rd_data,
    output wire             empty,
    output wire             full,
    output reg  [AW:0]      count
);
    localparam DEPTH = 1 << AW;

    reg [WIDTH-1:0] mem [0:DEPTH-1];
    reg [AW-1:0]    wptr, rptr;

    wire do_wr = wr_en & ~full;
    wire do_rd = rd_en & ~empty;

    assign empty   = (count == 0);
    assign full    = (count == DEPTH);
    assign rd_data = mem[rptr];

    always @(posedge clk) begin
        if (do_wr) mem[wptr] <= wr_data;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wptr  <= {AW{1'b0}};
            rptr  <= {AW{1'b0}};
            count <= {(AW+1){1'b0}};
        end else if (clr) begin
            wptr  <= {AW{1'b0}};
            rptr  <= {AW{1'b0}};
            count <= {(AW+1){1'b0}};
        end else begin
            if (do_wr) wptr <= wptr + 1'b1;
            if (do_rd) rptr <= rptr + 1'b1;
            case ({do_wr, do_rd})
                2'b10:   count <= count + 1'b1;
                2'b01:   count <= count - 1'b1;
                default: count <= count;
            endcase
        end
    end
endmodule
`default_nettype wire
